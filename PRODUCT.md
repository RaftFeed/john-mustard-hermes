# Product

<!-- impeccable:product-schema 1 -->

## Platform
web

## Users
John's owner manages and monitors a private WhatsApp assistant from a browser.
The owner requested the complete dashboard and delegated implementation decisions.

## Product Purpose
Inspect current state and manage prompts, knowledge, skills, MCP, tasks, and agenda
without navigating server files or issuing every action through WhatsApp.

## Capabilities and Constraints
Reuse John's SQLite and business modules. Node.js built-ins only; no npm dependencies.
Preserve WhatsApp behavior, per-chat data ownership, scheduler, and tool guardrails.
Changes to configuration need history and rollback. Owner-only authentication.
Self-host inside the existing repository; no external Sites hosting or production cutover.

## Operating Context
The Hermes text engine is a pilot with legacy as the default. External integrations
must report actual configured/probed state rather than invented healthy indicators.

## Assumptions
The owner can see all managed chat scopes in the dashboard, with explicit scope
labels. Dashboard access does not grant new WhatsApp permissions to chat participants.
Desktop is the main editing surface; mobile supports monitoring and ordinary edits.
Interface language is Indonesian, matching the conversation and bot configuration.
