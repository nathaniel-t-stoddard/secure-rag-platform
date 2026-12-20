variable "project_id" {
  description = "GCP project to deploy into."
  type        = string
}

variable "region" {
  description = "Region for Cloud Run and Artifact Registry."
  type        = string
  default     = "us-central1"
}

variable "name" {
  description = "Prefix for every resource."
  type        = string
  default     = "secure-rag"
}

variable "api_image_tag" {
  description = "Tag of the API image pushed to the Artifact Registry repository this module creates."
  type        = string
  default     = "latest"
}

variable "web_origin" {
  description = "Public origin of the web app (for example the Vercel URL), allowed by the API's CORS policy."
  type        = string
}

variable "database_url" {
  description = "URL for the rag_app role (NOBYPASSRLS): postgresql+asyncpg://rag_app:pass@host/rag?ssl=require. The API connects with this only."
  type        = string
  sensitive   = true
}

variable "database_owner_url" {
  description = "URL for the rag_owner role, used by the seed and worker jobs only: postgresql+asyncpg://rag_owner:pass@host/rag?ssl=require"
  type        = string
  sensitive   = true
}

variable "llm_mode" {
  description = "Answer generation: replay (recorded answers, no API calls) or live."
  type        = string
  default     = "replay"
  validation {
    condition     = contains(["replay", "live"], var.llm_mode)
    error_message = "llm_mode must be replay or live."
  }
}

variable "uploads_enabled" {
  description = "Accept uploads. Off for a public demo; on, a scheduled worker job ingests the queue every minute."
  type        = bool
  default     = false
}

variable "max_instances" {
  description = "Upper bound on API instances (cost guardrail)."
  type        = number
  default     = 3
}
