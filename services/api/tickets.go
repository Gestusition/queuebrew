package main

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"regexp"
	"time"

	"github.com/go-chi/chi/v5"
	"github.com/jackc/pgx/v5"
)

var ticketIDPattern = regexp.MustCompile(`^[0-9a-fA-F-]{36}$`)

type newTicketInput struct {
	MenuCategory string `json:"menuCategory"`
}
type ticketRecord struct {
	ID           string     `json:"id"`
	Number       int64      `json:"number"`
	Status       string     `json:"status"`
	CreatedAt    time.Time  `json:"createdAt"`
	CalledAt     *time.Time `json:"calledAt"`
	CompletedAt  *time.Time `json:"completedAt"`
	WaitingAhead int        `json:"waitingAhead"`
}

func (s *server) registerTicketRoutes(router chi.Router) {
	router.Post("/api/tickets", s.createTicket)
	router.Get("/api/tickets/queue", s.listTickets)
	router.Post("/api/tickets/next", s.callNextTicket)
	router.Get("/api/tickets/{id}", s.getTicket)
	router.Post("/api/tickets/{id}/cancel", s.cancelTicket)
	router.Post("/api/tickets/{id}/complete", s.completeTicket)
	s.registerPushRoutes(router)
}

func (s *server) listTickets(w http.ResponseWriter, r *http.Request) {
	if !requireKey(w, r, "STAFF_API_KEY") {
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), 5*time.Second)
	defer cancel()
	rows, err := s.db.Query(ctx, `SELECT id::text, number, status, created_at, called_at, completed_at
  FROM tickets WHERE status IN ('waiting', 'called')
  ORDER BY created_at, number LIMIT 50`)
	if err != nil {
		http.Error(w, "Queue unavailable", http.StatusServiceUnavailable)
		return
	}
	defer rows.Close()
	tickets := []ticketRecord{}
	for rows.Next() {
		var ticket ticketRecord
		if err := rows.Scan(&ticket.ID, &ticket.Number, &ticket.Status, &ticket.CreatedAt, &ticket.CalledAt, &ticket.CompletedAt); err != nil {
			http.Error(w, "Queue unavailable", http.StatusInternalServerError)
			return
		}
		tickets = append(tickets, ticket)
	}
	if rows.Err() != nil {
		http.Error(w, "Queue unavailable", http.StatusInternalServerError)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"tickets": tickets})
}

func (s *server) createTicket(w http.ResponseWriter, r *http.Request) {
	var input newTicketInput
	decoder := json.NewDecoder(http.MaxBytesReader(w, r.Body, 1024))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&input); err != nil && err != io.EOF {
		http.Error(w, "Invalid ticket", http.StatusBadRequest)
		return
	}
	if input.MenuCategory != "" && input.MenuCategory != "standard" && input.MenuCategory != "special" {
		http.Error(w, "Menu category must be standard or special", http.StatusBadRequest)
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), 5*time.Second)
	defer cancel()
	var queue int
	err := s.db.QueryRow(ctx, "SELECT occupancy FROM observations WHERE source <> 'demo' ORDER BY recorded_at DESC, id DESC LIMIT 1").Scan(&queue)
	if err != nil && !errors.Is(err, pgx.ErrNoRows) {
		http.Error(w, "Queue unavailable", http.StatusServiceUnavailable)
		return
	}
	ticket := ticketRecord{Status: "waiting"}
	err = s.db.QueryRow(ctx, `INSERT INTO tickets (queue_at_arrival, menu_category)
  VALUES ($1, NULLIF($2, '')) RETURNING id::text, number, created_at`,
		queue, input.MenuCategory).Scan(&ticket.ID, &ticket.Number, &ticket.CreatedAt)
	if err != nil {
		http.Error(w, "Could not create ticket", http.StatusInternalServerError)
		return
	}
	err = s.db.QueryRow(ctx, "SELECT COUNT(*) FROM tickets WHERE status = 'waiting' AND created_at < $1", ticket.CreatedAt).Scan(&ticket.WaitingAhead)
	if err != nil {
		http.Error(w, "Could not read queue", http.StatusInternalServerError)
		return
	}
	writeJSON(w, http.StatusCreated, ticket)
}

func (s *server) getTicket(w http.ResponseWriter, r *http.Request) {
	id := chi.URLParam(r, "id")
	if !ticketIDPattern.MatchString(id) {
		http.NotFound(w, r)
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), 5*time.Second)
	defer cancel()
	var ticket ticketRecord
	err := s.db.QueryRow(ctx, `SELECT id::text, number, status, created_at, called_at, completed_at
  FROM tickets WHERE id::text = $1`, id).Scan(
		&ticket.ID, &ticket.Number, &ticket.Status, &ticket.CreatedAt, &ticket.CalledAt, &ticket.CompletedAt)
	if errors.Is(err, pgx.ErrNoRows) {
		http.NotFound(w, r)
		return
	}
	if err != nil {
		http.Error(w, "Ticket unavailable", http.StatusInternalServerError)
		return
	}
	if ticket.Status == "waiting" {
		if err := s.db.QueryRow(ctx, `SELECT COUNT(*) FROM tickets
   WHERE status = 'waiting' AND created_at < $1`, ticket.CreatedAt).Scan(&ticket.WaitingAhead); err != nil {
			http.Error(w, "Queue unavailable", http.StatusInternalServerError)
			return
		}
	}
	writeJSON(w, http.StatusOK, ticket)
}

func (s *server) cancelTicket(w http.ResponseWriter, r *http.Request) {
	id := chi.URLParam(r, "id")
	if !ticketIDPattern.MatchString(id) {
		http.NotFound(w, r)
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
	var ticket ticketRecord
	err = tx.QueryRow(ctx, `UPDATE tickets SET status = 'cancelled'
  WHERE id::text = $1 AND status = 'waiting'
  RETURNING id::text, number, status, created_at, called_at, completed_at`, id).Scan(
		&ticket.ID, &ticket.Number, &ticket.Status, &ticket.CreatedAt, &ticket.CalledAt, &ticket.CompletedAt)
	if errors.Is(err, pgx.ErrNoRows) {
		http.Error(w, "Only waiting tickets can be cancelled", http.StatusConflict)
		return
	}
	if err != nil {
		http.Error(w, "Could not cancel ticket", http.StatusInternalServerError)
		return
	}
	if _, err := tx.Exec(ctx, "DELETE FROM push_subscriptions WHERE ticket_id::text = $1", id); err != nil {
		http.Error(w, "Could not cancel ticket", http.StatusInternalServerError)
		return
	}
	if err := tx.Commit(ctx); err != nil {
		http.Error(w, "Could not cancel ticket", http.StatusInternalServerError)
		return
	}
	writeJSON(w, http.StatusOK, ticket)
}

func (s *server) callNextTicket(w http.ResponseWriter, r *http.Request) {
	if !requireKey(w, r, "STAFF_API_KEY") {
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
	ticket := ticketRecord{}
	err = tx.QueryRow(ctx, `UPDATE tickets SET status = 'called', called_at = NOW()
  WHERE id = (
   SELECT id FROM tickets WHERE status = 'waiting'
   ORDER BY created_at, number LIMIT 1 FOR UPDATE SKIP LOCKED
  )
  RETURNING id::text, number, status, created_at, called_at, completed_at`).Scan(
		&ticket.ID, &ticket.Number, &ticket.Status, &ticket.CreatedAt, &ticket.CalledAt, &ticket.CompletedAt)
	if errors.Is(err, pgx.ErrNoRows) {
		http.Error(w, "No waiting tickets", http.StatusNotFound)
		return
	}
	if err != nil {
		http.Error(w, "Could not call ticket", http.StatusInternalServerError)
		return
	}
	if err := tx.Commit(ctx); err != nil {
		http.Error(w, "Could not call ticket", http.StatusInternalServerError)
		return
	}
	go s.notifyTicketTurn(ticket.ID, ticket.Number)
	writeJSON(w, http.StatusOK, ticket)
}

func (s *server) completeTicket(w http.ResponseWriter, r *http.Request) {
	if !requireKey(w, r, "STAFF_API_KEY") {
		return
	}
	id := chi.URLParam(r, "id")
	if !ticketIDPattern.MatchString(id) {
		http.NotFound(w, r)
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), 5*time.Second)
	defer cancel()
	var ticket ticketRecord
	err := s.db.QueryRow(ctx, `UPDATE tickets SET status = 'completed', completed_at = NOW()
  WHERE id::text = $1 AND status = 'called'
  RETURNING id::text, number, status, created_at, called_at, completed_at`, id).Scan(
		&ticket.ID, &ticket.Number, &ticket.Status, &ticket.CreatedAt, &ticket.CalledAt, &ticket.CompletedAt)
	if errors.Is(err, pgx.ErrNoRows) {
		http.Error(w, "Ticket is not called", http.StatusConflict)
		return
	}
	if err != nil {
		http.Error(w, "Could not complete ticket", http.StatusInternalServerError)
		return
	}
	writeJSON(w, http.StatusOK, ticket)
}
