package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"log"
	"net"
	"net/http"
	"net/http/httptest"
	"regexp"
	"strings"
	"testing"
	"time"
)

// testMaxRequestBodyBytes mirrors the 1 MiB request body cap the server enforces.
const testMaxRequestBodyBytes = 1 << 20

func TestReceiveSuperPlatformResultAcceptsNormalPayload(t *testing.T) {
	payload := []byte(`{"status":"ok","data":{"note":"hello"},"timestamp":"2026-01-01T00:00:00Z"}`)
	req := httptest.NewRequest(http.MethodPost, "/api/results", bytes.NewReader(payload))
	rec := httptest.NewRecorder()

	receiveSuperPlatformResultHandler(rec, req)

	if rec.Code != http.StatusOK {
		t.Fatalf("status = %d, want %d", rec.Code, http.StatusOK)
	}

	var ack map[string]interface{}
	if err := json.Unmarshal(rec.Body.Bytes(), &ack); err != nil {
		t.Fatalf("acknowledgment is not valid JSON: %v", err)
	}
	if ack["success"] != true {
		t.Errorf("success = %v, want true", ack["success"])
	}
	if _, ok := ack["message"]; !ok {
		t.Errorf("acknowledgment missing message field: %v", ack)
	}
}

func TestReceiveSuperPlatformResultRejectsOversizedBody(t *testing.T) {
	blob := strings.Repeat("a", testMaxRequestBodyBytes+1)
	payload := []byte(fmt.Sprintf(`{"status":"ok","data":{"blob":%q}}`, blob))
	if len(payload) <= testMaxRequestBodyBytes {
		t.Fatalf("test payload is %d bytes, want > %d", len(payload), testMaxRequestBodyBytes)
	}

	req := httptest.NewRequest(http.MethodPost, "/api/results", bytes.NewReader(payload))
	rec := httptest.NewRecorder()

	receiveSuperPlatformResultHandler(rec, req)

	if rec.Code != http.StatusRequestEntityTooLarge {
		t.Fatalf("status = %d, want %d", rec.Code, http.StatusRequestEntityTooLarge)
	}
}

func TestReceiveSuperPlatformResultRejectsMalformedJSON(t *testing.T) {
	req := httptest.NewRequest(http.MethodPost, "/api/results", strings.NewReader(`{"status":`))
	rec := httptest.NewRecorder()

	receiveSuperPlatformResultHandler(rec, req)

	if rec.Code != http.StatusBadRequest {
		t.Fatalf("status = %d, want %d", rec.Code, http.StatusBadRequest)
	}
}

func TestReceiveSuperPlatformResultRejectsOversizedBodyWithTrailingWhitespace(t *testing.T) {
	// A valid JSON value followed by more than the body limit in whitespace.
	// json.Decoder stops after the first value and never reads the rest, so the
	// size cap must be enforced by consuming the whole bounded body.
	payload := []byte(`{"status":"ok","data":{"note":"hello"},"timestamp":"2026-01-01T00:00:00Z"}`)
	payload = append(payload, bytes.Repeat([]byte(" "), testMaxRequestBodyBytes+1)...)

	req := httptest.NewRequest(http.MethodPost, "/api/results", bytes.NewReader(payload))
	rec := httptest.NewRecorder()

	receiveSuperPlatformResultHandler(rec, req)

	if rec.Code != http.StatusRequestEntityTooLarge {
		t.Fatalf("status = %d, want %d", rec.Code, http.StatusRequestEntityTooLarge)
	}
}

func TestReceiveSuperPlatformResultLogsPayloadSizeNotContent(t *testing.T) {
	const secret = "SUPER_SECRET_PAYLOAD_VALUE"
	payload := []byte(fmt.Sprintf(`{"status":"ok","data":{"note":%q},"timestamp":"2026-01-01T00:00:00Z"}`, secret))

	logs := captureLogs(t, func() {
		req := httptest.NewRequest(http.MethodPost, "/api/results", bytes.NewReader(payload))
		rec := httptest.NewRecorder()
		receiveSuperPlatformResultHandler(rec, req)
	})

	if strings.Contains(logs, secret) {
		t.Errorf("log output leaked payload content: %s", logs)
	}
	if !regexp.MustCompile(`Data received: \d+ bytes`).MatchString(logs) {
		t.Errorf("log output does not report payload size in bytes: %s", logs)
	}
}

func TestNewServerConfiguresTimeoutsAndLimits(t *testing.T) {
	srv := newServer("0.0.0.0:8888", http.NewServeMux())

	if srv.Addr != "0.0.0.0:8888" {
		t.Errorf("Addr = %q, want %q", srv.Addr, "0.0.0.0:8888")
	}
	if srv.Handler == nil {
		t.Error("Handler is nil, want the configured handler")
	}
	if srv.ReadHeaderTimeout != 5*time.Second {
		t.Errorf("ReadHeaderTimeout = %v, want %v", srv.ReadHeaderTimeout, 5*time.Second)
	}
	if srv.ReadTimeout != 10*time.Second {
		t.Errorf("ReadTimeout = %v, want %v", srv.ReadTimeout, 10*time.Second)
	}
	if srv.WriteTimeout != 15*time.Second {
		t.Errorf("WriteTimeout = %v, want %v", srv.WriteTimeout, 15*time.Second)
	}
	if srv.IdleTimeout != 60*time.Second {
		t.Errorf("IdleTimeout = %v, want %v", srv.IdleTimeout, 60*time.Second)
	}
	if srv.MaxHeaderBytes != 1<<14 {
		t.Errorf("MaxHeaderBytes = %d, want %d", srv.MaxHeaderBytes, 1<<14)
	}
}

func TestServerServesHealthAndRejectsOversizedPost(t *testing.T) {
	// Use a test-owned key so the test does not depend on API_KEY being unset
	// in the environment.
	setTestAPIKey(t, "test-api-key")

	router := http.NewServeMux()
	router.HandleFunc("/health", healthHandler)
	router.HandleFunc("/api/results", apiKeyAuthMiddleware(receiveSuperPlatformResultHandler))

	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatalf("failed to listen: %v", err)
	}
	srv := newServer(ln.Addr().String(), router)

	serveErr := make(chan error, 1)
	go func() { serveErr <- srv.Serve(ln) }()
	defer srv.Close()

	baseURL := "http://" + ln.Addr().String()

	resp, err := http.Get(baseURL + "/health")
	if err != nil {
		t.Fatalf("GET /health failed: %v", err)
	}
	resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		t.Errorf("GET /health status = %d, want %d", resp.StatusCode, http.StatusOK)
	}

	blob := strings.Repeat("a", testMaxRequestBodyBytes+1)
	payload := []byte(fmt.Sprintf(`{"status":"ok","data":{"blob":%q}}`, blob))
	req, err := http.NewRequest(http.MethodPost, baseURL+"/api/results", bytes.NewReader(payload))
	if err != nil {
		t.Fatalf("failed to build POST request: %v", err)
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("X-API-Key", "test-api-key")

	resp, err = http.DefaultClient.Do(req)
	if err != nil {
		t.Fatalf("POST /api/results failed: %v", err)
	}
	resp.Body.Close()
	if resp.StatusCode != http.StatusRequestEntityTooLarge {
		t.Errorf("oversized POST status = %d, want %d", resp.StatusCode, http.StatusRequestEntityTooLarge)
	}
}

func TestAPIKeyAuthMiddleware(t *testing.T) {
	tests := []struct {
		name       string
		serverKey  string
		requestKey string
		wantStatus int
	}{
		{"no server key rejects request without key", "", "", http.StatusServiceUnavailable},
		{"no server key rejects request with key", "", "anything", http.StatusServiceUnavailable},
		{"missing key", "test-api-key", "", http.StatusUnauthorized},
		{"wrong key", "test-api-key", "wrong", http.StatusUnauthorized},
		{"correct key", "test-api-key", "test-api-key", http.StatusOK},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			setTestAPIKey(t, tt.serverKey)

			called := false
			handler := apiKeyAuthMiddleware(func(w http.ResponseWriter, r *http.Request) {
				called = true
				w.WriteHeader(http.StatusOK)
			})

			req := httptest.NewRequest(http.MethodPost, "/api/results", strings.NewReader(`{}`))
			if tt.requestKey != "" {
				req.Header.Set("X-API-Key", tt.requestKey)
			}
			rec := httptest.NewRecorder()
			handler(rec, req)

			if rec.Code != tt.wantStatus {
				t.Errorf("status = %d, want %d", rec.Code, tt.wantStatus)
			}
			if wantCalled := tt.wantStatus == http.StatusOK; called != wantCalled {
				t.Errorf("next handler called = %v, want %v", called, wantCalled)
			}
		})
	}
}

// setTestAPIKey overrides the package-level config for the duration of the
// test, so tests do not depend on API_KEY being unset in the environment.
func setTestAPIKey(t *testing.T, key string) {
	t.Helper()
	prev := config.APIKey
	config.APIKey = key
	t.Cleanup(func() { config.APIKey = prev })
}

// captureLogs redirects the standard logger for the duration of fn and returns
// everything written.
func captureLogs(t *testing.T, fn func()) string {
	t.Helper()
	var buf bytes.Buffer
	prev := log.Writer()
	flags := log.Flags()
	log.SetOutput(&buf)
	log.SetFlags(0)
	defer func() {
		log.SetOutput(prev)
		log.SetFlags(flags)
	}()
	fn()
	return buf.String()
}
