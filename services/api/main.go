package main

import (
 "context"
 "encoding/json"
 "fmt"
 "io"
 "log"
 "net/http"
 "net/url"
 "os"
 "strconv"
 "sync"
 "time"

 "github.com/go-chi/chi/v5"
 "github.com/jackc/pgx/v5/pgxpool"
)

type observationInput struct {
 Arrivals int `json:"arrivals"`
 Departures int `json:"departures"`
 ObservedWaitMinutes *float64 `json:"observedWaitMinutes"`
}
type trendPoint struct {
 Label string `json:"label"`
 Occupancy int `json:"occupancy"`
}
type heatCell struct {
 Day string `json:"day"`
 Hour int `json:"hour"`
 Occupancy int `json:"occupancy"`
}
type prediction struct {
 WaitMinutes float64 `json:"waitMinutes"`
 RecommendedStaff int `json:"recommendedStaff"`
 ValidationMAE float64 `json:"validationMae"`
 TrainingSamples int `json:"trainingSamples"`
 TrainedAt string `json:"trainedAt"`
}
type dashboard struct {
 Occupancy int `json:"occupancy"`
 Arrivals int `json:"arrivals"`
 Departures int `json:"departures"`
 TodayArrivals int `json:"todayArrivals"`
 RecordedAt time.Time `json:"recordedAt"`
 DataSource string `json:"dataSource"`
 Prediction *prediction `json:"prediction"`
 Trend []trendPoint `json:"trend"`
 Heatmap []heatCell `json:"heatmap"`
 NotificationsEnabled bool `json:"notificationsEnabled"`
}
type server struct {
 db *pgxpool.Pool
 aiURL string
 client *http.Client
 location *time.Location
 alertMu sync.Mutex
 lastAlert time.Time
}

func main() {
 ctx := context.Background()
 db, err := pgxpool.New(ctx, os.Getenv("DATABASE_URL"))
 if err != nil { log.Fatal(err) }
 defer db.Close()
 if err := db.Ping(ctx); err != nil { log.Fatal(err) }
 location, err := time.LoadLocation("Europe/Istanbul")
 if err != nil { log.Fatal(err) }
 app := &server{db: db, aiURL: getenv("AI_URL", "http://ai:8000"), client: &http.Client{Timeout: 4*time.Second}, location: location}
 router := chi.NewRouter()
 router.Get("/api/health", func(w http.ResponseWriter, r *http.Request) {
  writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})
 })
 router.Get("/api/dashboard", app.getDashboard)
 router.Post("/api/observations", app.postObservation)
 log.Println("QueueBrew API listening on :8080")
 log.Fatal(http.ListenAndServe(":8080", router))
}

func (s *server) getDashboard(w http.ResponseWriter, r *http.Request) {
 ctx, cancel := context.WithTimeout(r.Context(), 8*time.Second)
 defer cancel()
 data := dashboard{Trend: []trendPoint{}, Heatmap: []heatCell{},
  NotificationsEnabled: os.Getenv("PUSHOVER_APP_TOKEN") != "" && os.Getenv("PUSHOVER_USER_KEY") != ""}
 err := s.db.QueryRow(ctx, `SELECT occupancy, arrivals, departures, recorded_at, source
  FROM observations ORDER BY recorded_at DESC, id DESC LIMIT 1`).Scan(
  &data.Occupancy, &data.Arrivals, &data.Departures, &data.RecordedAt, &data.DataSource)
 if err != nil { log.Printf("latest observation: %v", err); http.Error(w, "Dashboard data unavailable", http.StatusServiceUnavailable); return }

 if err := s.db.QueryRow(ctx, `SELECT COALESCE(SUM(arrivals), 0)::int
  FROM observations
  WHERE (recorded_at AT TIME ZONE 'Europe/Istanbul')::date =
    (NOW() AT TIME ZONE 'Europe/Istanbul')::date`).Scan(&data.TodayArrivals); err != nil {
  http.Error(w, "Dashboard totals unavailable", http.StatusInternalServerError); return
 }

 trendRows, err := s.db.Query(ctx, `SELECT to_char(recorded_at AT TIME ZONE 'Europe/Istanbul', 'HH24:MI'), occupancy
  FROM (SELECT recorded_at, occupancy FROM observations
    WHERE (recorded_at AT TIME ZONE 'Europe/Istanbul')::date = (NOW() AT TIME ZONE 'Europe/Istanbul')::date
    ORDER BY recorded_at DESC, id DESC LIMIT 12) recent
  ORDER BY recorded_at`)
 if err != nil { http.Error(w, "Trend unavailable", http.StatusInternalServerError); return }
 for trendRows.Next() {
  var point trendPoint
  if err := trendRows.Scan(&point.Label, &point.Occupancy); err != nil {
   trendRows.Close(); http.Error(w, "Trend unavailable", http.StatusInternalServerError); return
  }
  data.Trend = append(data.Trend, point)
 }
 err = trendRows.Err(); trendRows.Close()
 if err != nil { http.Error(w, "Trend unavailable", http.StatusInternalServerError); return }

 heatRows, err := s.db.Query(ctx, `SELECT (recorded_at AT TIME ZONE 'Europe/Istanbul')::date::text,
  EXTRACT(HOUR FROM recorded_at AT TIME ZONE 'Europe/Istanbul')::int, ROUND(AVG(occupancy))::int
  FROM observations WHERE recorded_at >= NOW() - INTERVAL '31 days'
  GROUP BY 1, 2 ORDER BY 1, 2`)
 if err != nil { http.Error(w, "Heat map unavailable", http.StatusInternalServerError); return }
 for heatRows.Next() {
  var cell heatCell
  if err := heatRows.Scan(&cell.Day, &cell.Hour, &cell.Occupancy); err != nil {
   heatRows.Close(); http.Error(w, "Heat map unavailable", http.StatusInternalServerError); return
  }
  data.Heatmap = append(data.Heatmap, cell)
 }
 err = heatRows.Err(); heatRows.Close()
 if err != nil { http.Error(w, "Heat map unavailable", http.StatusInternalServerError); return }

 query := url.Values{"occupancy": {strconv.Itoa(data.Occupancy)},
  "hour": {strconv.Itoa(time.Now().In(s.location).Hour())}}
 req, err := http.NewRequestWithContext(ctx, http.MethodGet, s.aiURL+"/predict?"+query.Encode(), nil)
 if err == nil {
  response, requestErr := s.client.Do(req)
  if requestErr == nil {
   if response.StatusCode == http.StatusOK {
    var result prediction
    if json.NewDecoder(response.Body).Decode(&result) == nil { data.Prediction = &result }
   }
   response.Body.Close()
  }
 }
 writeJSON(w, http.StatusOK, data)
}

func (s *server) postObservation(w http.ResponseWriter, r *http.Request) {
 var input observationInput
 decoder := json.NewDecoder(http.MaxBytesReader(w, r.Body, 1024))
 decoder.DisallowUnknownFields()
 if err := decoder.Decode(&input); err != nil ||
  input.Arrivals < 0 || input.Departures < 0 || input.Arrivals > 1000 || input.Departures > 1000 ||
  (input.ObservedWaitMinutes != nil && (*input.ObservedWaitMinutes < 0 || *input.ObservedWaitMinutes > 180)) {
  http.Error(w, "Invalid observation", http.StatusBadRequest); return
 }
 var extra any
 if err := decoder.Decode(&extra); err != io.EOF {
  http.Error(w, "Only one observation is allowed", http.StatusBadRequest); return
 }
 ctx, cancel := context.WithTimeout(r.Context(), 5*time.Second)
 defer cancel()
 tx, err := s.db.Begin(ctx)
 if err != nil { http.Error(w, "Database unavailable", http.StatusServiceUnavailable); return }
 defer tx.Rollback(ctx)
 if _, err := tx.Exec(ctx, "SELECT pg_advisory_xact_lock(41027)"); err != nil {
  http.Error(w, "Database unavailable", http.StatusServiceUnavailable); return
 }
 var previous int
 if err := tx.QueryRow(ctx, "SELECT occupancy FROM observations ORDER BY recorded_at DESC, id DESC LIMIT 1").Scan(&previous); err != nil {
  http.Error(w, "Database unavailable", http.StatusServiceUnavailable); return
 }
 occupancy := previous + input.Arrivals - input.Departures
 if occupancy < 0 { occupancy = 0 }
 if occupancy > 1000 { http.Error(w, "Occupancy exceeds supported range", http.StatusBadRequest); return }
 _, err = tx.Exec(ctx, `INSERT INTO observations
  (arrivals, departures, occupancy, observed_wait_minutes) VALUES ($1, $2, $3, $4)`,
  input.Arrivals, input.Departures, occupancy, input.ObservedWaitMinutes)
 if err != nil { http.Error(w, "Could not save observation", http.StatusInternalServerError); return }
 if err := tx.Commit(ctx); err != nil { http.Error(w, "Could not save observation", http.StatusInternalServerError); return }
 if occupancy >= 35 { go s.sendDemandAlert(occupancy) }
 writeJSON(w, http.StatusCreated, map[string]int{"occupancy": occupancy})
}

func (s *server) sendDemandAlert(occupancy int) {
 token, user := os.Getenv("PUSHOVER_APP_TOKEN"), os.Getenv("PUSHOVER_USER_KEY")
 if token == "" || user == "" { return }
 s.alertMu.Lock()
 if time.Since(s.lastAlert) < 30*time.Minute { s.alertMu.Unlock(); return }
 s.lastAlert = time.Now()
 s.alertMu.Unlock()
 values := url.Values{"token": {token}, "user": {user},
  "title": {"QueueBrew high demand"},
  "message": {fmt.Sprintf("Current occupancy is %d. Review the staffing recommendation.", occupancy)}}
 response, err := s.client.PostForm("https://api.pushover.net/1/messages.json", values)
 if err != nil { log.Printf("Pushover notification failed: %v", err); return }
 response.Body.Close()
 if response.StatusCode != http.StatusOK { log.Printf("Pushover returned HTTP %d", response.StatusCode) }
}

func writeJSON(w http.ResponseWriter, status int, value any) {
 w.Header().Set("Content-Type", "application/json")
 w.WriteHeader(status)
 if err := json.NewEncoder(w).Encode(value); err != nil { log.Printf("JSON response: %v", err) }
}
func getenv(name, fallback string) string {
 if value := os.Getenv(name); value != "" { return value }
 return fallback
}
