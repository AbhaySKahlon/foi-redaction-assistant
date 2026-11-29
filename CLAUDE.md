# Rules for this project
- Never read, print, open or search the .env file, and never print environment variables. It holds the Agentaus API key.
- Never hardcode API keys or secrets in any file.
- Never run git commit or git push. The user does all Git operations.
- Tests must never call the real Agentaus API; use httpx.MockTransport.
