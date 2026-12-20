{{- define "rag.fullname" -}}
{{- if contains .Chart.Name .Release.Name -}}{{ .Release.Name | trunc 50 | trimSuffix "-" }}
{{- else -}}{{ printf "%s-%s" .Release.Name .Chart.Name | trunc 50 | trimSuffix "-" }}{{- end -}}
{{- end -}}

{{- define "rag.labels" -}}
app.kubernetes.io/name: {{ .Chart.Name }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version }}
{{- end -}}

{{- define "rag.selector" -}}
app.kubernetes.io/name: {{ .root.Chart.Name }}
app.kubernetes.io/instance: {{ .root.Release.Name }}
app.kubernetes.io/component: {{ .component }}
{{- end -}}

{{- define "rag.apiSecret" -}}
{{- default (printf "%s-api" (include "rag.fullname" .)) .Values.secrets.existing.api -}}
{{- end -}}

{{- define "rag.ownerSecret" -}}
{{- default (printf "%s-owner" (include "rag.fullname" .)) .Values.secrets.existing.owner -}}
{{- end -}}

{{- define "rag.apiImage" -}}
{{ .Values.api.image.repository }}:{{ default .Chart.AppVersion .Values.api.image.tag }}
{{- end -}}

{{- define "rag.webImage" -}}
{{ .Values.web.image.repository }}:{{ default .Chart.AppVersion .Values.web.image.tag }}
{{- end -}}

{{/* Settings every backend process reads. Each workload adds only the credentials it uses. */}}
{{- define "rag.commonEnv" -}}
- name: ENVIRONMENT
  value: production
- name: CORS_ORIGINS
  value: {{ toJson .Values.api.corsOrigins | quote }}
{{- range $k, $v := .Values.api.env }}
- name: {{ $k }}
  value: {{ $v | quote }}
{{- end }}
{{- end -}}

{{/* The worker and seed job write documents of every classification, so they connect as the owner. */}}
{{- define "rag.ownerUrl" -}}
- name: DATABASE_OWNER_URL
  valueFrom: {secretKeyRef: {name: {{ include "rag.ownerSecret" . }}, key: DATABASE_OWNER_URL}}
{{- end -}}

{{- define "rag.waitForPostgres" -}}
{{- if .Values.postgres.enabled }}
initContainers:
  - name: wait-for-postgres
    image: {{ .Values.postgres.image }}
    command: [sh, -c, "until pg_isready -h {{ include "rag.fullname" . }}-postgres -U postgres -d rag; do sleep 2; done"]
    securityContext: {{- toYaml .Values.containerSecurityContext | nindent 6 }}
    resources: {requests: {cpu: 10m, memory: 16Mi}, limits: {cpu: 100m, memory: 64Mi}}
{{- end }}
{{- end -}}
