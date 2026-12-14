What this repo does: Job-Hunt is a personal job-hunting platform with a FastAPI backend, a React web app, a background worker that scrapes IT job boards  

and scores job matches, and an optional Discord bot. It stores profiles, jobs, tailored LaTeX resumes, and application logs in PostgreSQL, and uses Redis 

for rate limiting and background match queues.                                                                                                            

Assumed load: A small multi-user web app (tens of users, a few thousand jobs) deployed on Render Free + Supabase + Redis (or Docker Compose with 1 web

server and 1 worker process).                                                                                                                             

──────

Must fix

        

1\. Interview notes pretend to save and disappear on page reload (frontend/src/pages/ApplicationsPage.tsx:L106-115)

    • What this is: Each row on the Applications page has an input box for interview notes and a "Lưu ghi chú" button.

    • Problem: handleSaveNotes only shows a green success toast without calling any backend API or saving to browser storage. When a user types notes,

    clicks "Lưu ghi chú", and refreshes the page, all notes are lost.                                                                                     

    • Fix: Add an optional notes field to ApplicationLog and PATCH /api/v1/applications/{id}/status (or a small PATCH /{id}/notes endpoint), and send it

    from handleSaveNotes.                                                                                                                                 

    • If we skip it: Users lose their interview notes while believing the app saved them.

2\. Background daily-batch job state lives in a single Python process dict (backend/app/api/v1/endpoints/[jobs.py](http://jobs.py):L53,L302-352)

    • What this is: When an admin calls POST /api/v1/jobs/daily-batch?background=true, the API stores the run status in *SCAN*RUNS (an in-memory

    dictionary) and starts an asyncio task inside the web process.                                                                                        

    • Problem: If the server restarts, runs more than one worker process, or scales across instances, GET /api/v1/jobs/daily-batch/{run\_id} returns 404

    because the other process does not have *SCAN*RUNS. The dict also grows forever and never frees old runs.                                             

    • Fix: Push daily-batch jobs through the same Redis queue + HSET with TTL (time-to-live, automatic expiry) pattern used in

    backend/app/services/matching/match\_[queue.py](http://queue.py), and run them in [worker.py](http://worker.py).

    • If we skip it: Background scans disappear on container restarts or multi-worker setups, and long scrapes run inside the web server process.

3\. SSRF check resolves DNS separately from the HTTP request (backend/app/services/extraction/url\_[fetcher.py](http://fetcher.py):L16-49,L120-161)                              

    • What this is: Before fetching a user-submitted job URL, is\_safe\_public\_url checks that the hostname does not point to a private or cloud-metadata IP

    address (SSRF = Server-Side Request Forgery, tricking the server into calling internal networks).

    • Problem: is\_safe\_public\_url calls socket.getaddrinfo first, and then httpx.AsyncClient resolves the domain a second time when opening the socket. A

    domain with a short DNS cache (DNS rebinding) can return a public IP during the check and 127.0.0.1 or 169.254.169.254 during the actual request.     

    • Fix: Pin the validated IP address in a custom httpx transport or connect directly to the checked IP with the original Host header and TLS SNI       

    (Server Name Indication, the hostname sent during HTTPS handshake).                                                                                   

    • If we skip it: An attacker can bypass the check with DNS rebinding and probe internal services or cloud metadata endpoints.

4\. Leading-wildcard ILIKE on full job descriptions forces a full table scan (backend/app/api/v1/endpoints/[jobs.py](http://jobs.py):L86-95)        

    • What this is: The public GET /api/v1/jobs endpoint filters jobs by keyword using Job.description.ilike("%keyword%").

    • Problem: A LIKE '%text%' search on an unindexed TEXT column cannot use normal B-tree indexes. With thousands of long job descriptions, every

    keystroke in the search box scans every active row in PostgreSQL.                                                                                     

    • Fix: Add a PostgreSQL GIN trigram (pg\_trgm) index or full-text tsvector index on (title, company\_name, description), or drop Job.description from

    the quick keyword filter if title + company + normalized skills are enough.                                                                           

    • If we skip it: Database CPU and search latency spike as the jobs table grows.

──────    

Should fix

5\. Sort option "Độ phù hợp cao nhất" on JobsPage ignores match scores (frontend/src/pages/JobsPage.tsx:L228-235)   

    • What this is: The Jobs page has a sort dropdown with "Mới nhất", "Lương cao nhất", and "Độ phù hợp cao nhất".

    • Problem: Because GET /api/v1/jobs does not include per-user match scores, the match\_score branch falls back to sorting by posted\_at—identical to    

    "Mới nhất". A user choosing "Độ phù hợp cao nhất" gets results sorted by date, not relevance.

    • Fix: Either fetch the user's match scores when authenticated and sort by them (with a clear fallback note for guests), or remove the match\_score 

    option from JobsPage since RecommendationsPage already ranks by match score.

    • If we skip it: Users see a broken sort control that does not do what its label promises.

6\. ApplicationsPage calls setPage inside useMemo during render (frontend/src/pages/ApplicationsPage.tsx:L85-88)

    • What this is: Pagination slicing computes paginated inside a useMemo hook.

    • Problem: Line 86 runs if (page > totalPages) setPage(totalPages); while React is rendering. Updating state during render triggers React warnings and

    extra render cycles when a filter shrinks totalPages below page.

    • Fix: Clamp the page index (const safePage = Math.min(page, totalPages)) when slicing, or move setPage(totalPages) into a useEffect (like JobsPage 

    does).

    • If we skip it: Filtering on page 2+ can cause React render-phase state-update errors.

7\. No automated tests for [system.py](http://system.py) purge/reset or JIT PDF recompile in [resumes.py](http://resumes.py) (backend/app/api/v1/endpoints/[system.py](http://system.py):L21-72,              

backend/app/api/v1/endpoints/[resumes.py](http://resumes.py):L194-209)

    • What this is: purge\_database deletes records across 10 tables in foreign-key order, and download\_resume\_pdf recompiles missing PDFs on disk from 

    resume.latex\_source.

    • Problem: Neither path has a test in backend/tests/. A future foreign-key change or a missing latex\_source edge case will only be caught in      

    production.

    • Fix: Add one integration test for POST /api/v1/system/purge-database (verifying confirm=false rejects and matches\_only only deletes JobMatch) and 

    one test for GET /api/v1/resumes/{id}/pdf when pdf\_path is missing on disk.

    • If we skip it: Foreign-key errors during database cleanup or broken PDF downloads after container restarts go unnoticed.

8\. Duplicated get_candidate_for_current_user helper in two endpoint modules (backend/app/api/v1/endpoints/[resumes.py](http://resumes.py):L31-43,

backend/app/api/v1/endpoints/[applications.py](http://applications.py):L24-32)

    • What this is: Both [resumes.py](http://resumes.py) and [applications.py](http://applications.py) define the exact same async def get\_candidate\_for\_current\_user(db, current\_user) function that    

    looks up or bootstraps a 1-to-1 Candidate row.

    • Problem: Two copies of the same user-to-candidate resolution logic must be kept in sync by hand.

    • Fix: Move get\_candidate\_for\_current\_user into app/core/[security.py](http://security.py) (or CandidateRepository) as a single shared FastAPI dependency and delete both   

    local copies.

    • If we skip it: Any change to how 1-to-1 candidate creation works can drift between resumes and applications.

──────      

Nice to have

9\. clean_storage_artifacts can miss the active LaTeX storage directory (backend/app/services/system\_[service.py](http://service.py):L49-66,

backend/app/services/tailoring/latex\_[compiler.py](http://compiler.py):L30-34)

    • What this is: LaTeXCompiler.get\_storage\_root() tries /app/storage/resumes, then &lt;repo&gt;/backend/storage/resumes, then /tmp/jobhunter\_resumes.        

    • Problem: SystemService.clean\_storage\_artifacts() only deletes &lt;repo&gt;/backend/storage/{resumes,tailored\_resumes}, so if LaTeXCompiler fell back to   

    /tmp/jobhunter\_resumes (or /app/storage/resumes when cwd differs), old PDFs stay on disk after a purge.        

    • Fix: Reuse LaTeXCompiler.get\_storage\_root() inside clean\_storage\_artifacts() instead of re-deriving the path.

    • If we skip it: Stale PDF files remain in /tmp after an admin database purge.

──────

Verdict: Mostly healthy with solid auth isolation, security headers, and CI checks; fix #1 (fake note save) and #2 (in-memory daily-batch state) first,   

then #3–#4 before higher load.

Lean: -15 lines (merging get_candidate_for_current_user and reusing LaTeXCompiler.get_storage_root()).

Not checked: Line-by-line review of all 9 HTML/API job scrapers in backend/app/services/collectors/, the full backend/app/services/tailoring/             

prompt/renderer internals, discord-bot/src/, and live browser rendering of the React app.