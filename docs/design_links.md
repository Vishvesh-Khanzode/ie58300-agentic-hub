# Design documents behind the final build

These documents were written while the build was designed. They explain each decision and its formulas, and give the checks run on the model's data before the build. The refusal rules of Inbound, Sorting and Load are in `refusal_rules.md` in this folder. Where a document and the code differ, the code and `CHANGES.md` are what was built: in particular the Conventional baseline now includes Dispatch's four own-information rules (`code/same_rules.py`).

| Document | What it covers |
|---|---|
| [Final design: the live agentic hub](https://claude.ai/artifact/PD4bBnsbWB3s5c9rJ1vkb2) | The three layers (reports, requests, decisions), the architecture, Dispatch's decisions, formulas 1 to 10, switches and presets, outputs, checks, repository |
| [Pre-build checks](https://claude.ai/artifact/TkHYM6kRFk5MR5NyeJ6G3o) | Tests on the frozen model's runs before building: foresight in departures, D6 on the real loader, door order, one projection per evaluation, hold triggers, chains of holds; the expected results |
| [Dispatch agent: formulas for D4, D3 and D1](https://claude.ai/artifact/Uax7c7qspFbHH9ygEedELo) | The loader projection, the hold value and the dock rule, with worked examples on C2 trailers |
| [The Dispatch story](https://claude.ai/artifact/G6tVnXfgeukwUV59GuJZyr) | Plain-words account of how Dispatch's part reached the live design |
| [Build brief](https://claude.ai/artifact/L6RGwJAXUTn89dAKeXvjV7) | The dashboard design and the full build prompt |

The documents are shared from the Dispatch owner's account. If a link does not open, ask the team for a PDF export.
