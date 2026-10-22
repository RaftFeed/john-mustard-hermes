package main

import (
	"context"
	"fmt"
	"os"
	"time"

	"go.mau.fi/whatsmeow"
	"go.mau.fi/whatsmeow/store"
)

// The pinned fork's baked-in WhatsApp version is rejected with error 405.
func init() {
	if os.Getenv("MEOW_REFRESH_WA_VERSION") != "true" {
		return
	}
	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	defer cancel()
	version, err := whatsmeow.GetLatestVersion(ctx, nil)
	if err != nil {
		fmt.Fprintln(os.Stderr, "Cannot discover WhatsApp version:", err)
		os.Exit(1)
	}
	store.SetWAVersion(*version)
	fmt.Fprintln(os.Stderr, "Using current WhatsApp version:", version)
}
