package main

import (
	"context"
	"crypto/subtle"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"net/http"
	"net/url"
	"os"
	"regexp"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/go-chi/chi/v5"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

type observationInput struct {
	Arrivals            int      `json:"arrivals"`
	Departures          int      `json:"departures"`
	ObservedWaitMinutes *float64 `json:"observedWaitMinutes"`
	ServiceSeconds      *float64 `json:"serviceSeconds"`
	MenuCategory        string   `json:"menuCategory"`
	EventID             string   `json:"eventId"`
}
type trendPoint struct {
	Label     string `json:"label"`
	Occupancy int    `json:"occupancy"`
}
type heatCell struct {
	Day       string `json:"day"`
	Hour      int    `json:"hour"`
	Occupancy int    `json:"occupancy"`
}
type prediction struct {
	WaitMinutes      float64  `json:"waitMinutes"`
	RecommendedStaff *int     `json:"recommendedStaff"`
	ValidationMAE    *float64 `json:"validationMae"`
	TrainingSamples  int      `json:"trainingSamples"`
	TrainedAt        string   `json:"trainedAt"`
	Algorithm        string   `json:"algorithm"`
}
type dashboard struct {
	Occupancy            int          `json:"occupancy"`
	Arrivals             int          `json:"arrivals"`
	Departures           int          `json:"departures"`
	TodayArrivals        int          `json:"todayArrivals"`
	RecordedAt           *time.Time   `json:"recordedAt"`
	DataSource           string       `json:"dataSource"`
	HasData              bool         `json:"hasData"`
	WaitingTickets       int          `json:"waitingTickets"`
	Prediction           *prediction  `json:"prediction"`
	Trend                []trendPoint `json:"trend"`
	Heatmap              []heatCell   `json:"heatmap"`
	NotificationsEnabled bool         `json:"notificationsEnabled"`
}
type server struct {
	db        *pgxpool.Pool
	aiURL     string
	client    *http.Client
	location  *time.Location
	alertMu   sync.Mutex
	lastAlert time.Time
}

func main() {
	if len(os.Args) > 1 && os.Args[1] == "vapid-keys" {
		if err := printVAPIDKeys(); err != nil {
			log.Fatal(err)
		}
		return
	}
	if err := validateRuntimeConfig(); err != nil {
		log.Fatal(err)
	}
	ctx := context.Background()
	db, err := pgxpool.New(ctx, os.Getenv("DATABASE_URL"))
	if err != nil {
		log.Fatal(err)
	}
	defer db.Close()
	if err := db.Ping(ctx); err != nil {
		log.Fatal(err)
	}
	location, err := time.LoadLocation("Europe/Istanbul")
	if err != nil {
		log.Fatal(err)
	}
	app := &server{db: db, aiURL: getenv("AI_URL", "http://ai:8000"), client: &http.Client{Timeout: 4 * time.Second}, location: location}
	router := chi.NewRouter()
	router.Get("/api/health", func(w http.ResponseWriter, r *http.Request) {
		writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})
	})
	router.Get("/api/dashboard", app.getDashboard)
	router.Post("/api/observations", app.postObservation)
	app.registerTicketRoutes(router)
	app.registerPlanningRoutes(router)
	log.Println("QueueBrew API listening on :8080")
	server := &http.Server{
		Addr: ":8080", Handler: router,
		ReadHeaderTimeout: 5 * time.Second,
		ReadTimeout:       10 * time.Second,
		WriteTimeout:      15 * time.Second,
		IdleTimeout:       60 * time.Second,
	}
	log.Fatal(server.ListenAndServe())
}

func (s *server) getDashboard(w http.ResponseWriter, r *http.Request) {
	ctx, cancel := context.WithTimeout(r.Context(), 8*time.Second)
	defer cancel()
	data := dashboard{Trend: []trendPoint{}, Heatmap: []heatCell{},
		NotificationsEnabled: os.Getenv("PUSHOVER_APP_TOKEN") != "" && os.Getenv("PUSHOVER_USER_KEY") != ""}
	err := s.db.QueryRow(ctx, `SELECT occupancy, arrivals, departures, recorded_at, source
  FROM observations WHERE source <> 'demo' ORDER BY recorded_at DESC, id DESC LIMIT 1`).Scan(
		&data.Occupancy, &data.Arrivals, &data.Departures, &data.RecordedAt, &data.DataSource)
	if err != nil && !errors.Is(err, pgx.ErrNoRows) {
		log.Printf("latest observation: %v", err)
		http.Error(w, "Dashboard data unavailable", http.StatusServiceUnavailable)
		return
	}
	data.HasData = err == nil

	if err := s.db.QueryRow(ctx, `SELECT COALESCE(SUM(arrivals), 0)::int
  FROM observations
  WHERE source <> 'demo' AND (recorded_at AT TIME ZONE 'Europe/Istanbul')::date =
    (NOW() AT TIME ZONE 'Europe/Istanbul')::date`).Scan(&data.TodayArrivals); err != nil {
		http.Error(w, "Dashboard totals unavailable", http.StatusInternalServerError)
		return
	}

	trendRows, err := s.db.Query(ctx, `SELECT to_char(recorded_at AT TIME ZONE 'Europe/Istanbul', 'HH24:MI'), occupancy
  FROM (SELECT recorded_at, occupancy FROM observations
    WHERE source <> 'demo' AND (recorded_at AT TIME ZONE 'Europe/Istanbul')::date = (NOW() AT TIME ZONE 'Europe/Istanbul')::date
    ORDER BY recorded_at DESC, id DESC LIMIT 12) recent
  ORDER BY recorded_at`)
	if err != nil {
		http.Error(w, "Trend unavailable", http.StatusInternalServerError)
		return
	}
	for trendRows.Next() {
		var point trendPoint
		if err := trendRows.Scan(&point.Label, &point.Occupancy); err != nil {
			trendRows.Close()
			http.Error(w, "Trend unavailable", http.StatusInternalServerError)
			return
		}
		data.Trend = append(data.Trend, point)
	}
	err = trendRows.Err()
	trendRows.Close()
	if err != nil {
		http.Error(w, "Trend unavailable", http.StatusInternalServerError)
		return
	}

	heatRows, err := s.db.Query(ctx, `SELECT (recorded_at AT TIME ZONE 'Europe/Istanbul')::date::text,
  EXTRACT(HOUR FROM recorded_at AT TIME ZONE 'Europe/Istanbul')::int, ROUND(AVG(occupancy))::int
  FROM observations WHERE source <> 'demo' AND recorded_at >= NOW() - INTERVAL '31 days'
  GROUP BY 1, 2 ORDER BY 1, 2`)
	if err != nil {
		http.Error(w, "Heat map unavailable", http.StatusInternalServerError)
		return
	}
	for heatRows.Next() {
		var cell heatCell
		if err := heatRows.Scan(&cell.Day, &cell.Hour, &cell.Occupancy); err != nil {
			heatRows.Close()
			http.Error(w, "Heat map unavailable", http.StatusInternalServerError)
			return
		}
		data.Heatmap = append(data.Heatmap, cell)
	}
	err = heatRows.Err()
	heatRows.Close()
	if err != nil {
		http.Error(w, "Heat map unavailable", http.StatusInternalServerError)
		return
	}

	if err := s.db.QueryRow(ctx, "SELECT COUNT(*) FROM tickets WHERE status = 'waiting'").Scan(&data.WaitingTickets); err != nil {
		http.Error(w, "Ticket count unavailable", http.StatusInternalServerError)
		return
	}
	if !data.HasData {
		writeJSON(w, http.StatusOK, data)
		return
	}

	query := url.Values{"occupancy": {strconv.Itoa(data.Occupancy)},
		"hour": {strconv.Itoa(time.Now().In(s.location).Hour())}}
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, s.aiURL+"/predict?"+query.Encode(), nil)
	if err == nil {
		response, requestErr := s.client.Do(req)
		if requestErr == nil {
			if response.StatusCode == http.StatusOK {
				var result prediction
				if json.NewDecoder(response.Body).Decode(&result) == nil {
					data.Prediction = &result
				}
			}
			response.Body.Close()
		}
	}
	writeJSON(w, http.StatusOK, data)
}

func (s *server) postObservation(w http.ResponseWriter, r *http.Request) {
	if !requireKey(w, r, "SENSOR_API_KEY") {
		return
	}
	var input observationInput
	decoder := json.NewDecoder(http.MaxBytesReader(w, r.Body, 1024))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&input); err != nil ||
		input.Arrivals < 0 || input.Departures < 0 || input.Arrivals > 1000 || input.Departures > 1000 ||
		(input.ObservedWaitMinutes != nil && (*input.ObservedWaitMinutes < 0 || *input.ObservedWaitMinutes > 180)) ||
		(input.ServiceSeconds != nil && (*input.ServiceSeconds <= 0 || *input.ServiceSeconds > 3600)) ||
		(input.MenuCategory != "" && input.MenuCategory != "standard" && input.MenuCategory != "special") ||
		(input.EventID != "" && !eventIDPattern.MatchString(input.EventID)) ||
		(input.Arrivals == 0 && input.Departures == 0 && input.ObservedWaitMinutes == nil && input.ServiceSeconds == nil) {
		http.Error(w, "Invalid observation", http.StatusBadRequest)
		return
	}
	var extra any
	if err := decoder.Decode(&extra); err != io.EOF {
		http.Error(w, "Only one observation is allowed", http.StatusBadRequest)
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), 5*time.Second)
	defer cancel()
	tx, err := s.db.Begin(ctx)
	if err != nil {
		http.Error(w, "Database unavailable", http.StatusServiceUnavailable)
		return
	}
	defer tx.Rollback(ctx)
	if _, err := tx.Exec(ctx, "SELECT pg_advisory_xact_lock(41027)"); err != nil {
		http.Error(w, "Database unavailable", http.StatusServiceUnavailable)
		return
	}
	var previous int
	if err := tx.QueryRow(ctx, "SELECT occupancy FROM observations WHERE source <> 'demo' ORDER BY recorded_at DESC, id DESC LIMIT 1").Scan(&previous); err != nil && !errors.Is(err, pgx.ErrNoRows) {
		http.Error(w, "Database unavailable", http.StatusServiceUnavailable)
		return
	}
	occupancy := previous + input.Arrivals - input.Departures
	if occupancy < 0 {
		occupancy = 0
	}
	if occupancy > 1000 {
		http.Error(w, "Occupancy exceeds supported range", http.StatusBadRequest)
		return
	}
	err = tx.QueryRow(ctx, `INSERT INTO observations
  (arrivals, departures, occupancy, observed_wait_minutes, service_seconds, menu_category, event_id, source)
  VALUES ($1, $2, $3, $4, $5, NULLIF($6, ''), NULLIF($7, '')::uuid, 'sensor')
  ON CONFLICT (event_id) WHERE event_id IS NOT NULL DO NOTHING
  RETURNING occupancy`,
		input.Arrivals, input.Departures, occupancy, input.ObservedWaitMinutes,
		input.ServiceSeconds, input.MenuCategory, input.EventID).Scan(&occupancy)
	if errors.Is(err, pgx.ErrNoRows) {
		if rollbackErr := tx.Rollback(ctx); rollbackErr != nil {
			log.Printf("duplicate observation rollback: %v", rollbackErr)
		}
		writeJSON(w, http.StatusOK, map[string]bool{"duplicate": true})
		return
	}
	if err != nil {
		http.Error(w, "Could not save observation", http.StatusInternalServerError)
		return
	}
	if err := tx.Commit(ctx); err != nil {
		http.Error(w, "Could not save observation", http.StatusInternalServerError)
		return
	}
	if occupancy >= 35 {
		go s.sendDemandAlert(occupancy)
	}
	writeJSON(w, http.StatusCreated, map[string]int{"occupancy": occupancy})
}

func (s *server) sendDemandAlert(occupancy int) {
	token, user := os.Getenv("PUSHOVER_APP_TOKEN"), os.Getenv("PUSHOVER_USER_KEY")
	if token == "" || user == "" {
		return
	}
	s.alertMu.Lock()
	if time.Since(s.lastAlert) < 30*time.Minute {
		s.alertMu.Unlock()
		return
	}
	s.lastAlert = time.Now()
	s.alertMu.Unlock()
	values := url.Values{"token": {token}, "user": {user},
		"title":   {"QueueBrew high demand"},
		"message": {fmt.Sprintf("Current occupancy is %d. Review the staffing recommendation.", occupancy)}}
	response, err := s.client.PostForm("https://api.pushover.net/1/messages.json", values)
	if err != nil {
		log.Printf("Pushover notification failed: %v", err)
		return
	}
	response.Body.Close()
	if response.StatusCode != http.StatusOK {
		log.Printf("Pushover returned HTTP %d", response.StatusCode)
	}
}

func writeJSON(w http.ResponseWriter, status int, value any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	if err := json.NewEncoder(w).Encode(value); err != nil {
		log.Printf("JSON response: %v", err)
	}
}
func getenv(name, fallback string) string {
	if value := os.Getenv(name); value != "" {
		return value
	}
	return fallback
}

var eventIDPattern = regexp.MustCompile(`^[0-9a-fA-F-]{36}$`)

func validateRuntimeConfig() error {
	if getenv("APP_ENV", "development") != "production" {
		return nil
	}
	required := []string{
		"DATABASE_URL", "SENSOR_API_KEY", "STAFF_API_KEY",
		"PUSHOVER_APP_TOKEN", "PUSHOVER_USER_KEY",
		"VAPID_PUBLIC_KEY", "VAPID_PRIVATE_KEY", "VAPID_SUBJECT",
	}
	for _, name := range required {
		if strings.TrimSpace(os.Getenv(name)) == "" {
			return fmt.Errorf("%s is required when APP_ENV=production", name)
		}
	}
	for _, name := range []string{"SENSOR_API_KEY", "STAFF_API_KEY"} {
		value := os.Getenv(name)
		if len(value) < 32 || strings.Contains(value, "queuebrew-local") || strings.HasPrefix(value, "replace-") {
			return fmt.Errorf("%s must be a unique production secret with at least 32 characters", name)
		}
	}
	if os.Getenv("SENSOR_API_KEY") == os.Getenv("STAFF_API_KEY") {
		return fmt.Errorf("SENSOR_API_KEY and STAFF_API_KEY must be different")
	}
	for _, name := range []string{"PUSHOVER_APP_TOKEN", "PUSHOVER_USER_KEY", "VAPID_PUBLIC_KEY", "VAPID_PRIVATE_KEY"} {
		if strings.HasPrefix(strings.TrimSpace(os.Getenv(name)), "replace-") {
			return fmt.Errorf("%s must be set to a real production value", name)
		}
	}
	if strings.Contains(os.Getenv("DATABASE_URL"), "queuebrew_dev") || strings.Contains(os.Getenv("DATABASE_URL"), "replace-") {
		return fmt.Errorf("DATABASE_URL must use the production database password")
	}
	subject := os.Getenv("VAPID_SUBJECT")
	if strings.HasSuffix(subject, "@example.com") || strings.HasSuffix(subject, ".local") ||
		(!strings.HasPrefix(subject, "https://") && (!strings.Contains(subject, "@") || strings.Contains(subject, ":"))) {
		return fmt.Errorf("VAPID_SUBJECT must be a real email address or HTTPS URL")
	}
	return nil
}

func requireKey(w http.ResponseWriter, r *http.Request, envName string) bool {
	expected := os.Getenv(envName)
	if expected == "" {
		http.Error(w, "API key is not configured", http.StatusServiceUnavailable)
		return false
	}
	authorization := r.Header.Get("Authorization")
	if !strings.HasPrefix(authorization, "Bearer ") {
		http.Error(w, "Unauthorized", http.StatusUnauthorized)
		return false
	}
	supplied := strings.TrimPrefix(authorization, "Bearer ")
	if len(supplied) != len(expected) || subtle.ConstantTimeCompare([]byte(supplied), []byte(expected)) != 1 {
		http.Error(w, "Unauthorized", http.StatusUnauthorized)
		return false
	}
	return true
}
