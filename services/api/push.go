package main

import (
	"context"
	"encoding/json"
	"fmt"
	"log"
	"net"
	"net/http"
	"net/url"
	"os"
	"strings"
	"time"

	webpush "github.com/SherClockHolmes/webpush-go"
	"github.com/go-chi/chi/v5"
)

type pushSubscriptionInput struct {
	Endpoint string `json:"endpoint"`
	Keys     struct {
		P256dh string `json:"p256dh"`
		Auth   string `json:"auth"`
	} `json:"keys"`
}

func (s *server) registerPushRoutes(router chi.Router) {
	router.Get("/api/push/config", func(w http.ResponseWriter, r *http.Request) {
		key := os.Getenv("VAPID_PUBLIC_KEY")
		writeJSON(w, http.StatusOK, map[string]any{
			"enabled":   key != "" && os.Getenv("VAPID_PRIVATE_KEY") != "",
			"publicKey": key,
		})
	})
	router.Post("/api/tickets/{id}/subscription", s.saveSubscription)
}

func (s *server) saveSubscription(w http.ResponseWriter, r *http.Request) {
	if os.Getenv("VAPID_PUBLIC_KEY") == "" || os.Getenv("VAPID_PRIVATE_KEY") == "" {
		http.Error(w, "Push is not configured", http.StatusServiceUnavailable)
		return
	}
	id := chi.URLParam(r, "id")
	if !ticketIDPattern.MatchString(id) {
		http.NotFound(w, r)
		return
	}
	var input pushSubscriptionInput
	decoder := json.NewDecoder(http.MaxBytesReader(w, r.Body, 4096))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&input); err != nil ||
		!validPushEndpoint(input.Endpoint) ||
		len(input.Keys.P256dh) < 40 || len(input.Keys.P256dh) > 200 ||
		len(input.Keys.Auth) < 16 || len(input.Keys.Auth) > 100 {
		http.Error(w, "Invalid push subscription", http.StatusBadRequest)
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), 5*time.Second)
	defer cancel()
	var exists bool
	err := s.db.QueryRow(ctx, "SELECT EXISTS(SELECT 1 FROM tickets WHERE id::text = $1)", id).Scan(&exists)
	if err != nil {
		http.Error(w, "Ticket unavailable", http.StatusServiceUnavailable)
		return
	}
	if !exists {
		http.NotFound(w, r)
		return
	}
	_, err = s.db.Exec(ctx, `INSERT INTO push_subscriptions (ticket_id, endpoint, p256dh, auth)
  VALUES ($1::uuid, $2, $3, $4)
  ON CONFLICT (endpoint) DO UPDATE SET ticket_id = EXCLUDED.ticket_id,
   p256dh = EXCLUDED.p256dh, auth = EXCLUDED.auth`,
		id, input.Endpoint, input.Keys.P256dh, input.Keys.Auth)
	if err != nil {
		http.Error(w, "Could not save subscription", http.StatusInternalServerError)
		return
	}
	writeJSON(w, http.StatusCreated, map[string]bool{"subscribed": true})
}

func validPushEndpoint(endpoint string) bool {
	if len(endpoint) > 2048 {
		return false
	}
	parsed, err := url.Parse(endpoint)
	if err != nil || parsed.Scheme != "https" || parsed.User != nil || parsed.Fragment != "" {
		return false
	}
	if parsed.Port() != "" && parsed.Port() != "443" {
		return false
	}
	host := strings.ToLower(parsed.Hostname())
	if host == "" || net.ParseIP(host) != nil {
		return false
	}
	allowed := []string{
		"fcm.googleapis.com",
		"updates.push.services.mozilla.com",
		"web.push.apple.com",
	}
	for _, entry := range allowed {
		if host == entry {
			return true
		}
	}
	return strings.HasSuffix(host, ".notify.windows.com")
}

func (s *server) notifyTicketTurn(ticketID string, number int64) {
	publicKey, privateKey := os.Getenv("VAPID_PUBLIC_KEY"), os.Getenv("VAPID_PRIVATE_KEY")
	if publicKey == "" || privateKey == "" {
		return
	}
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	defer cancel()
	rows, err := s.db.Query(ctx, "SELECT endpoint, p256dh, auth FROM push_subscriptions WHERE ticket_id::text = $1", ticketID)
	if err != nil {
		log.Printf("push subscriptions: %v", err)
		return
	}
	subscriptions := []webpush.Subscription{}
	for rows.Next() {
		var subscription webpush.Subscription
		if err := rows.Scan(&subscription.Endpoint, &subscription.Keys.P256dh, &subscription.Keys.Auth); err == nil {
			subscriptions = append(subscriptions, subscription)
		}
	}
	rows.Close()
	payload, _ := json.Marshal(map[string]string{
		"title": "QueueBrew",
		"body":  fmt.Sprintf("Ticket #%d is now called.", number),
		"url":   "/ticket?id=" + ticketID,
	})
	for _, subscription := range subscriptions {
		response, err := webpush.SendNotificationWithContext(ctx, payload, &subscription, &webpush.Options{
			Subscriber:      getenv("VAPID_SUBJECT", "admin@queuebrew.local"),
			VAPIDPublicKey:  publicKey,
			VAPIDPrivateKey: privateKey,
			TTL:             300,
			HTTPClient:      s.client,
		})
		if err != nil {
			log.Printf("ticket push failed: %v", err)
			continue
		}
		response.Body.Close()
		if response.StatusCode == http.StatusGone || response.StatusCode == http.StatusNotFound {
			_, _ = s.db.Exec(ctx, "DELETE FROM push_subscriptions WHERE endpoint = $1", subscription.Endpoint)
		} else if response.StatusCode >= 300 {
			log.Printf("ticket push returned HTTP %d", response.StatusCode)
		}
	}
}

func printVAPIDKeys() error {
	privateKey, publicKey, err := webpush.GenerateVAPIDKeys()
	if err != nil {
		return err
	}
	fmt.Printf("VAPID_PUBLIC_KEY=%s\nVAPID_PRIVATE_KEY=%s\n", publicKey, privateKey)
	return nil
}
