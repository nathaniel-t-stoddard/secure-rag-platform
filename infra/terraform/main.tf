locals {
  api_image = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.images.repository_id}/api:${var.api_image_tag}"
  # Which identity reads which secret. The API never gets the owner URL; the jobs never get the JWT secret.
  secret_readers = {
    "database-url"        = ["api"]
    "jwt-secret"          = ["api"]
    "context-signing-key" = ["api", "jobs"]
    "anthropic-api-key"   = ["api"]
    "database-owner-url"  = ["jobs"]
  }
  secret_grants = merge([
    for secret, readers in local.secret_readers : { for r in readers : "${secret}/${r}" => { secret = secret, reader = r } }
  ]...)
  common_env = {
    ENVIRONMENT     = "production"
    LLM_MODE        = var.llm_mode
    UPLOADS_ENABLED = tostring(var.uploads_enabled)
  }
}

resource "google_project_service" "apis" {
  for_each = toset(concat(
    ["run.googleapis.com", "artifactregistry.googleapis.com", "secretmanager.googleapis.com"],
    var.uploads_enabled ? ["cloudscheduler.googleapis.com"] : [],
  ))
  service            = each.value
  disable_on_destroy = false
}

resource "google_artifact_registry_repository" "images" {
  repository_id = var.name
  format        = "DOCKER"
  location      = var.region
  description   = "Secure RAG container images"
  cleanup_policies {
    id     = "keep-recent"
    action = "KEEP"
    most_recent_versions { keep_count = 10 }
  }
  depends_on = [google_project_service.apis]
}

# --- identities: the API and the jobs run as separate service accounts ---------------------------
resource "google_service_account" "this" {
  for_each     = toset(["api", "jobs"])
  account_id   = "${var.name}-${each.value}"
  display_name = "Secure RAG ${each.value}"
}

resource "google_secret_manager_secret" "this" {
  for_each  = local.secret_readers
  secret_id = "${var.name}-${each.key}"
  replication {
    auto {}
  }
  depends_on = [google_project_service.apis]
}

resource "google_secret_manager_secret_iam_member" "reads" {
  for_each  = local.secret_grants
  secret_id = google_secret_manager_secret.this[each.value.secret].id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.this[each.value.reader].email}"
}

resource "random_password" "generated" {
  for_each = toset(["jwt-secret", "context-signing-key"])
  length   = 48
  special  = false
}

resource "google_secret_manager_secret_version" "generated" {
  for_each    = random_password.generated
  secret      = google_secret_manager_secret.this[each.key].id
  secret_data = each.value.result
}

resource "google_secret_manager_secret_version" "database_url" {
  secret      = google_secret_manager_secret.this["database-url"].id
  secret_data = var.database_url
}

resource "google_secret_manager_secret_version" "database_owner_url" {
  secret      = google_secret_manager_secret.this["database-owner-url"].id
  secret_data = var.database_owner_url
}

# The Anthropic key is added out of band (never through Terraform variables), and only for live mode:
#   printf %s "$KEY" | gcloud secrets versions add secure-rag-anthropic-api-key --data-file=-

# --- API service ---------------------------------------------------------------------------------
resource "google_cloud_run_v2_service" "api" {
  name                = "${var.name}-api"
  location            = var.region
  ingress             = "INGRESS_TRAFFIC_ALL"
  deletion_protection = false

  template {
    service_account = google_service_account.this["api"].email
    scaling {
      min_instance_count = 0
      max_instance_count = var.max_instances
    }
    containers {
      image = local.api_image
      ports { container_port = 8000 }
      resources {
        limits            = { cpu = "2", memory = "2Gi" } # embedding model and cross-encoder run in-process
        cpu_idle          = true
        startup_cpu_boost = true
      }
      dynamic "env" {
        for_each = merge(local.common_env, { CORS_ORIGINS = jsonencode([var.web_origin]) })
        content {
          name  = env.key
          value = env.value
        }
      }
      dynamic "env" {
        for_each = {
          DATABASE_URL        = "database-url"
          JWT_SECRET          = "jwt-secret"
          CONTEXT_SIGNING_KEY = "context-signing-key"
        }
        content {
          name = env.key
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.this[env.value].secret_id
              version = "latest"
            }
          }
        }
      }
      dynamic "env" {
        for_each = var.llm_mode == "live" ? [1] : []
        content {
          name = "ANTHROPIC_API_KEY"
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.this["anthropic-api-key"].secret_id
              version = "latest"
            }
          }
        }
      }
      startup_probe {
        http_get { path = "/health" }
        period_seconds    = 3
        failure_threshold = 40
      }
      liveness_probe {
        tcp_socket { port = 8000 }
      }
    }
  }
  depends_on = [google_secret_manager_secret_iam_member.reads, google_secret_manager_secret_version.generated, google_secret_manager_secret_version.database_url]
}

# Public demo: anyone can call the API. Every data route still needs a persona token, and row-level
# security filters what that persona's queries return.
resource "google_cloud_run_v2_service_iam_member" "public" {
  name     = google_cloud_run_v2_service.api.name
  location = var.region
  role     = "roles/run.invoker"
  member   = "allUsers"
}

# --- jobs: seed (migrations, context key, corpus) and, with uploads on, the ingestion worker ---------
resource "google_cloud_run_v2_job" "this" {
  for_each = merge(
    { seed = ["/app/backend/docker/migrate-and-seed.sh"] },
    var.uploads_enabled ? { worker = ["rag-worker", "--once"] } : {},
  )
  name                = "${var.name}-${each.key}"
  location            = var.region
  deletion_protection = false
  template {
    template {
      service_account = google_service_account.this["jobs"].email
      max_retries     = 2
      timeout         = "900s"
      containers {
        image   = local.api_image
        command = each.value
        resources {
          limits = { cpu = "2", memory = "2Gi" }
        }
        dynamic "env" {
          for_each = local.common_env
          content {
            name  = env.key
            value = env.value
          }
        }
        dynamic "env" {
          # The worker needs only the owner URL; the seed job also stores the context-signing key.
          for_each = merge(
            { DATABASE_OWNER_URL = "database-owner-url" },
            each.key == "seed" ? { CONTEXT_SIGNING_KEY = "context-signing-key" } : {},
          )
          content {
            name = env.key
            value_source {
              secret_key_ref {
                secret  = google_secret_manager_secret.this[env.value].secret_id
                version = "latest"
              }
            }
          }
        }
      }
    }
  }
  depends_on = [google_secret_manager_secret_iam_member.reads, google_secret_manager_secret_version.database_owner_url]
}

# With uploads on, Cloud Scheduler drains the ingestion queue every minute (the job exits when it is empty).
resource "google_service_account" "scheduler" {
  count        = var.uploads_enabled ? 1 : 0
  account_id   = "${var.name}-scheduler"
  display_name = "Secure RAG worker scheduler"
}

resource "google_cloud_run_v2_job_iam_member" "scheduler_runs_worker" {
  count    = var.uploads_enabled ? 1 : 0
  name     = google_cloud_run_v2_job.this["worker"].name
  location = var.region
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.scheduler[0].email}"
}

resource "google_cloud_scheduler_job" "worker" {
  count     = var.uploads_enabled ? 1 : 0
  name      = "${var.name}-worker"
  region    = var.region
  schedule  = "* * * * *"
  time_zone = "Etc/UTC"
  http_target {
    http_method = "POST"
    uri         = "https://run.googleapis.com/v2/projects/${var.project_id}/locations/${var.region}/jobs/${google_cloud_run_v2_job.this["worker"].name}:run"
    oauth_token {
      service_account_email = google_service_account.scheduler[0].email
    }
  }
  depends_on = [google_project_service.apis, google_cloud_run_v2_job_iam_member.scheduler_runs_worker]
}
