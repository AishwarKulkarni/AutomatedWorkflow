---
status: accepted
---

# Native Python UIAutomation Worker and WinRT OCR

Opensky uses PowerShell 5.1 subprocesses with embedded C# for Windows UI Automation (adding 1–2 s cold start and forcing complex `"ready"`/`"late"`/`"unsent"` fallback paths) and bundles `tesseract-wasm` with a binarization mask that only recognizes bright white ASCII text on dark colored buttons. Because Python on Windows can speak directly to COM and WinRT, we decided to build a **dedicated persistent Python `IUIAutomation` worker process** (`src/drivers/uia_worker.py`) paired with `ctypes` `SendInput` (including wheel scroll) and **Windows 11 native offline WinRT OCR (`Windows.Media.Ocr`)** (`src/drivers/ocr.py`).

## Considered Options
- **Reuse Opensky's PowerShell 5.1 + C# script:** Proven code, but pays heavy subprocess startup latency and keeps a workaround class Python doesn't need.
- **Bundle Tesseract with Opensky's mask:** Cross-platform, but misses dark-on-light UI buttons (Explorer, Notepad, Chrome, Settings) and adds extra assets.
- **Native Python `IUIAutomation` worker + WinRT OCR (chosen):** ~20× faster cold response, handles both light-on-dark and dark-on-light Unicode labels with zero extra weight downloads, and still runs UIA out-of-process so hung third-party apps can be terminated cleanly.

## Consequences
- We must port and test **all** of Opensky's Windows UIA safety invariants (`PER_MONITOR_AWARE_V2`, opaque SHA-256 `RuntimeId`, `Edit`/`IsPassword`/`IsOffscreen` exclusion, two-phase `InvokePattern` press, no fallback click on ambiguous timeout) in `pytest`.
- WinRT OCR remains strictly secondary to UIA and **point/label-only** — it can never trigger clicks directly.
