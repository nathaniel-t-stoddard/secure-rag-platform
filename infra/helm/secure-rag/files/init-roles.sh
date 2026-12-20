#!/bin/sh
# Creates the database roles once, as the Postgres superuser. Run by the postgres image on first
# start (docker-entrypoint-initdb.d), by CI before migrations, and by the Helm chart's init job.
#
#   rag_owner  owns the schema; runs migrations and the ingestion worker. Not a superuser.
#   rag_reader group role every row-level-security policy is written for (NOLOGIN, NOBYPASSRLS).
#   rag_app    the API's login: a member of rag_reader, so RLS filters everything it reads.
set -eu
: "${RAG_DB:=rag}"
: "${RAG_OWNER_PASSWORD:?set RAG_OWNER_PASSWORD}"
: "${RAG_APP_PASSWORD:?set RAG_APP_PASSWORD}"

psql -v ON_ERROR_STOP=1 --username "${POSTGRES_USER:-postgres}" --dbname "${POSTGRES_DB:-postgres}" \
  -v db="$RAG_DB" -v owner_pw="$RAG_OWNER_PASSWORD" -v app_pw="$RAG_APP_PASSWORD" <<'SQL'
SELECT format('CREATE ROLE rag_owner LOGIN NOSUPERUSER NOCREATEROLE NOBYPASSRLS PASSWORD %L', :'owner_pw')
  WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'rag_owner') \gexec
SELECT 'CREATE ROLE rag_reader NOLOGIN NOBYPASSRLS'
  WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'rag_reader') \gexec
SELECT format('CREATE ROLE rag_app LOGIN NOSUPERUSER NOBYPASSRLS IN ROLE rag_reader PASSWORD %L', :'app_pw')
  WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'rag_app') \gexec
SELECT format('CREATE DATABASE %I OWNER rag_owner', :'db')
  WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = :'db') \gexec
\connect :db
-- Extensions need a superuser; the owner role then uses them.
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;
REVOKE ALL ON DATABASE :"db" FROM PUBLIC;
GRANT CONNECT ON DATABASE :"db" TO rag_owner, rag_app;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
ALTER SCHEMA public OWNER TO rag_owner;
SQL
