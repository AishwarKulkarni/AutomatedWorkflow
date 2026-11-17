# 01: Stateless Context Window

**What to build:**
Every user query starts with a clean, stateless context window. Previous conversational turns are not retained in memory or fed back into subsequent Groq LLM requests. The assistant processes each instruction with full focus on the prompt, catalog, and current target tools.

**Blocked by:** None (can start immediately)

**Status:** done

- [x] Clear in-memory conversation history prior to executing each new prompt turn.
- [x] Ensure system prompt, dynamic workflow catalog, and action manifest are cleanly reinjected per turn.
- [x] Verify multi-turn interactions do not retain stale context or exceed LLM token limits over extended sessions.
- [x] Preserve chat transcript archiving on disk without contaminating the active LLM context.
