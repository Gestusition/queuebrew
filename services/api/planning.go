package main

import (
	"io"
	"net/http"

	"github.com/go-chi/chi/v5"
)

func (s *server) registerPlanningRoutes(router chi.Router) {
	router.Get("/api/plan", s.proxyAI("/plan", "application/json"))
	router.Get("/api/arena.csv", s.proxyAI("/arena.csv", "text/csv"))
}

func (s *server) proxyAI(path, contentType string) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		req, err := http.NewRequestWithContext(r.Context(), http.MethodGet, s.aiURL+path, nil)
		if err != nil {
			http.Error(w, "Planning service unavailable", http.StatusServiceUnavailable)
			return
		}
		response, err := s.client.Do(req)
		if err != nil {
			http.Error(w, "Planning service unavailable", http.StatusServiceUnavailable)
			return
		}
		defer response.Body.Close()
		w.Header().Set("Content-Type", contentType)
		w.Header().Set("Cache-Control", "no-store")
		w.WriteHeader(response.StatusCode)
		_, _ = io.Copy(w, response.Body)
	}
}
