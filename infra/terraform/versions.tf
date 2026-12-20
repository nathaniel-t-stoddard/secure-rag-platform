terraform {
  required_version = ">= 1.6"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = ">= 6.0, < 8.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }
  # Use a remote backend with encryption for anything shared: state holds the generated JWT secret and context-signing key.
  # backend "gcs" { bucket = "YOUR_STATE_BUCKET", prefix = "secure-rag" }
}

provider "google" {
  project = var.project_id
  region  = var.region
}
