# WgcSharp window capture backend

Upstream: https://github.com/Giltanas/WgcSharp
Commit: 16450f1fade51ed13bcfaa2555bcb4ddd4019dd3
License: MIT; see LICENSE. WgcBackend.cs derives from original Git blob 2e4ed7138f933b1ac305a0a42c9814ea82677d48.

Local changes: retain the first available frame because an unchanged WPF window can produce only one frame; the caller rejects blank pixels before issuing an input frame. Report received-frame count when no usable frame is returned. Original static-window regression received one discarded frame; its corrected replay retains the control pixels.

Only the HWND-bound Windows.Graphics.Capture backend is compiled. The desktop-duplication fallback, window discovery and PrintWindow are not included. Caller retains process/project identity, frame lifetime, bounds/DPI, focus and input checks.
