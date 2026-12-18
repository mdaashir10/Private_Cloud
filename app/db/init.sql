CREATE TABLE IF NOT EXISTS links (
  id         BIGSERIAL PRIMARY KEY,
  code       TEXT        NOT NULL UNIQUE,
  url        TEXT        NOT NULL,
  clicks     BIGINT      NOT NULL DEFAULT 0,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT links_code_format CHECK (code ~ '^[A-Za-z0-9]{6,12}$'),
  CONSTRAINT links_url_length  CHECK (char_length(url) <= 2048)
);
CREATE INDEX IF NOT EXISTS links_created_at_idx ON links (created_at DESC);
