-- Lab web app data on D1. Run: npx wrangler d1 execute lab --file schema.sql (add --remote for the real one)
-- Each data book (attendance, reservations, notices, order_requests, work, budget, db) is a set of tabs;
-- a tab is a grid of text cells as JSON. ver goes up by exactly 1 on every write (else the write fails:
-- someone else wrote first, and the request runs again on fresh data).
CREATE TABLE IF NOT EXISTS tabs (
  book TEXT NOT NULL, tab TEXT NOT NULL, pos INTEGER NOT NULL DEFAULT 0, grid TEXT NOT NULL,
  ver INTEGER NOT NULL DEFAULT 1, updated_at TEXT, updated_by TEXT, PRIMARY KEY (book, tab));
CREATE TRIGGER IF NOT EXISTS tabs_ver BEFORE UPDATE ON tabs WHEN NEW.ver != OLD.ver + 1
BEGIN SELECT RAISE(ABORT, 'conflict'); END;

-- Whole files: config (Asset Manager 설정.json), stock (재고 색인), catalog (재고 파일 id → 이름),
-- calendar:<id> (copy of a Google calendar, kept by the cron).
CREATE TABLE IF NOT EXISTS files (
  id TEXT PRIMARY KEY, name TEXT, mime TEXT, text TEXT NOT NULL DEFAULT '', ver INTEGER NOT NULL DEFAULT 1, updated_at TEXT);
CREATE TRIGGER IF NOT EXISTS files_ver BEFORE UPDATE ON files WHEN NEW.ver != OLD.ver + 1
BEGIN SELECT RAISE(ABORT, 'conflict'); END;

CREATE TABLE IF NOT EXISTS logs (id INTEGER PRIMARY KEY, book TEXT, tab TEXT, row TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS props (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS cache (k TEXT PRIMARY KEY, v TEXT, until INTEGER);
CREATE TABLE IF NOT EXISTS outbox (id INTEGER PRIMARY KEY, msg TEXT NOT NULL, at TEXT, tries INTEGER NOT NULL DEFAULT 0, error TEXT);
-- Google refresh token of the lab owner account (Gmail send, Calendar read).
CREATE TABLE IF NOT EXISTS secrets (k TEXT PRIMARY KEY, v TEXT);

-- Stock files from Dropbox (2026-12-17): the copy every Mac reads (data = the file, base64). Only the Mac
-- holding the sync lease (props STOCK_LEASE) writes here; edits wait in the db tab '재고 수정'.
CREATE TABLE IF NOT EXISTS stock_files (
  id TEXT PRIMARY KEY, name TEXT, folder TEXT, data TEXT NOT NULL, rev TEXT, ver INTEGER NOT NULL DEFAULT 1, synced_at TEXT);

-- Agent tokens (2026-12-18, mcp.js): one lab member each, read or write; only the SHA-256 is kept.
CREATE TABLE IF NOT EXISTS agent_tokens (id TEXT PRIMARY KEY, name TEXT NOT NULL, member TEXT NOT NULL,
  scope TEXT NOT NULL, hash TEXT NOT NULL UNIQUE, created_at TEXT, created_by TEXT, expires_at TEXT, last_used TEXT, revoked_at TEXT);
