# Deploys LoanLens to Cloud Run from source (Cloud Build builds the Dockerfile).
# Needs the gcloud CLI, signed in (gcloud auth login), and a project with billing.
#   .\deploy.ps1 -Project my-project-id
# The Gemini API key goes into Secret Manager once; it is never put on the command line or in the image.
param(
    [Parameter(Mandatory = $true)][string]$Project,
    [string]$Region = "asia-south1",
    [string]$Service = "loanlens",
    [string]$Model = "gemini-4-hydrogen",
    [string]$CheckModel = "gemini-4-hydrogen"
)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

gcloud config set project $Project
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com secretmanager.googleapis.com

# Create the secret from .env the first time (reads GEMINI_API_KEY=... from the local .env file).
$exists = gcloud secrets list --filter="name~gemini-api-key" --format="value(name)"
if (-not $exists) {
    $line = Get-Content .env | Where-Object { $_ -match '^GEMINI_API_KEY=' } | Select-Object -First 1
    if (-not $line) { throw "Put GEMINI_API_KEY=... in .env first." }
    $key = $line.Substring("GEMINI_API_KEY=".Length).Trim()
    $tmp = New-TemporaryFile
    [IO.File]::WriteAllText($tmp, $key)
    gcloud secrets create gemini-api-key --replication-policy=automatic --data-file=$tmp
    Remove-Item $tmp
}

# Let Cloud Run's runtime service account read the secret.
$number = gcloud projects describe $Project --format="value(projectNumber)"
gcloud secrets add-iam-policy-binding gemini-api-key `
    --member="serviceAccount:$number-compute@developer.gserviceaccount.com" `
    --role="roles/secretmanager.secretAccessor" | Out-Null

gcloud run deploy $Service --source . --region $Region --allow-unauthenticated `
    --set-secrets "GEMINI_API_KEY=gemini-api-key:latest" `
    --set-env-vars "LOANLENS_MODEL=$Model,LOANLENS_CHECK_MODEL=$CheckModel" `
    --memory 1Gi --cpu 1 --timeout 900 --concurrency 10 --max-instances 3

gcloud run services describe $Service --region $Region --format="value(status.url)"
