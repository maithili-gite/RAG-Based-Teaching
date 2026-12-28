# RAG-Based AI Teaching Assistant (Free Cloud-Native Stack)

An AI-powered educational video assistant refactored for **$0/month live cloud deployment** using **React.js (Vite)** on **Vercel**, **FastAPI** on **Hugging Face Spaces (Docker)**, **Supabase (PostgreSQL + `pgvector` + Storage)**, **Groq API (`whisper-large-v3-turbo` & `llama-3.1-8b-instant`)**, and **FastEmbed (`BAAI/bge-small-en-v1.5`)**.

Students and educators can upload lecture videos to cloud storage, extract lightweight 16 kHz mono MP3 audio in `/tmp/`, transcribe via Groq Whisper, generate 384-dim CPU-friendly embeddings with FastEmbed, index into Supabase `pgvector`, and stream grounded answers with clickable source timestamps that jump directly to the exact moment in the lecture player.

---

## Architecture & Tech Stack ($0/Month Free Tier)

- **Frontend:** React.js + Vite + React Router DOM + Axios (deployed on **Vercel** with `frontend/vercel.json` SPA rewrites)
- **Backend:** FastAPI + Uvicorn (deployed on **Hugging Face Spaces** Docker on port `7860` via `backend/Dockerfile`)
- **Video Storage:** **Supabase Storage** (`lecture-videos` bucket) with HTTP range-request seeking for clickable timestamps
- **Database & Vector Search:** **Supabase PostgreSQL + `pgvector`** (`videos`, `video_chunks` with `vector(384)` + HNSW index, `chat_history`)
- **Audio Extraction:** **FFmpeg** (`-vn -ac 1 -ar 16000 -b:a 32k` `.mp3` in `/tmp/`, cleaned up after transcription)
- **Speech-to-Text:** **Groq API** (`whisper-large-v3-turbo`, `verbose_json` segment timestamps)
- **Embeddings:** **FastEmbed** (`BAAI/bge-small-en-v1.5`, 384-dim, singleton CPU execution)
- **Answer LLM:** **Groq API** (`llama-3.1-8b-instant`) with Server-Sent Events (SSE) token streaming and strict anti-hallucination guardrails

---

## Project Folder Structure

```text
rag-teaching-assistant/
├── backend/
│   ├── app/
│   │   ├── routers/
│   │   │   ├── chat.py
│   │   │   └── videos.py
│   │   ├── services/
│   │   │   ├── embedder.py
│   │   │   ├── pipeline.py
│   │   │   ├── preprocessor.py
│   │   │   ├── rag.py
│   │   │   ├── retriever.py
│   │   │   ├── storage.py
│   │   │   ├── transcriber.py
│   │   │   └── video_processor.py
│   │   ├── config.py
│   │   ├── database.py
│   │   └── main.py
│   ├── Dockerfile
│   ├── requirements.txt
│   └── supabase_schema.sql
├── frontend/
│   ├── src/
│   │   ├── components/
│   │   ├── pages/
│   │   ├── services/
│   │   │   └── api.js
│   │   ├── App.jsx
│   │   └── main.jsx
│   ├── package.json
│   ├── vercel.json
│   └── vite.config.js
├── .env.example
├── .gitignore
└── README.md
```

---

## Free Cloud Deployment Guide ($0/Month)

### Step 1: Set Up Supabase (Database + `pgvector` + Storage)
1. Create a free project at [supabase.com](https://supabase.com).
2. Open **SQL Editor** and run the contents of [`backend/supabase_schema.sql`](backend/supabase_schema.sql) to enable `vector`, create `videos`, `video_chunks` (with HNSW cosine index), and `chat_history`.
3. Open **Storage** → **New Bucket**:
   - Name: `lecture-videos`
   - Enable **Public bucket** (recommended for fast range-seeking in `<video>` players; signed URLs are also supported automatically).
4. Gather your credentials from **Project Settings**:
   - `SUPABASE_URL`: Project URL (`https://<project-ref>.supabase.co`)
   - `SUPABASE_SERVICE_ROLE_KEY`: Service Role secret key (for backend uploads/deletes)
   - `SUPABASE_DB_URL`: **Connect** → Connection string (URI, Transaction/Session pooler or Direct URI with your database password).

### Step 2: Get a Free Groq API Key
1. Create a free account at [console.groq.com](https://console.groq.com).
2. Generate an API key and save it as `GROQ_API_KEY`.

### Step 3: Deploy Backend to Hugging Face Spaces (Docker)
1. Create a new **Space** at [huggingface.co/new-space](https://huggingface.co/new-space):
   - **SDK:** `Docker` (Blank template)
   - **Hardware:** `CPU basic` (Free, 16 GB RAM)
2. Push the contents of `backend/` to your Space repository (so `Dockerfile`, `requirements.txt`, `supabase_schema.sql`, and `app/` are at the Space root).
3. In the Space **Settings → Variables and secrets**, add:
   - **Secrets:**
     - `GROQ_API_KEY`
     - `SUPABASE_SERVICE_ROLE_KEY`
     - `SUPABASE_DB_URL`
   - **Variables:**
     - `APP_ENV=production`
     - `SUPABASE_URL=https://your-project-ref.supabase.co`
     - `SUPABASE_STORAGE_BUCKET=lecture-videos`
     - `CORS_ORIGINS=http://localhost:5173,https://your-vercel-app.vercel.app`
4. Once built, verify your backend health endpoint at:
   `https://<your-hf-username>-<your-space-name>.hf.space/api/health`

### Step 4: Deploy Frontend to Vercel
1. Import the repository at [vercel.com/new](https://vercel.com/new) and set **Root Directory** to `rag-teaching-assistant/frontend`.
2. Add the environment variable:
   - `VITE_API_BASE_URL=https://<your-hf-username>-<your-space-name>.hf.space`
3. Deploy! `frontend/vercel.json` ensures client-side React Router paths (`/dashboard`, `/videos`, `/chat`, `/transcript`, etc.) resolve cleanly on refresh.
4. Copy your live Vercel URL and add it to `CORS_ORIGINS` in your Hugging Face Space variables.

---

## Local Development

### 1. Environment Variables
Copy `.env.example` to `.env` in `rag-teaching-assistant/` (or `backend/.env`) and fill in your Groq and Supabase credentials.

### 2. Backend Setup
```powershell
cd rag-teaching-assistant\backend
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```
- API Docs: `http://127.0.0.1:8000/docs`
- Health Check: `http://127.0.0.1:8000/api/health`

### 3. Frontend Setup
```powershell
cd rag-teaching-assistant\frontend
npm install
npm run dev
```
- Frontend App: `http://localhost:5173`
