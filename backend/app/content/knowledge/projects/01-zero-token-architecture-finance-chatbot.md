---
id: zero-token-architecture-finance-chatbot
type: project
section: Projects
title: Zero Token Architecture Finance Chatbot
url: /projects#zero-token-architecture-finance-chatbot
order: 51
updated: 2026-12-28
---

## Zero Token Architecture Finance Chatbot
Context: Freelance project for a small finance company in Pune. Code: https://github.com/grtc97/zero-token-architecture-finance-chatbot
Description: A corporate-finance assistant built to reduce LLM token usage and cost. A low-cost router model sends each message to a deterministic "artifact" wherever one can answer it with zero LLM tokens, and escalates to a paid LLM only for questions that need it. The router asks for missing inputs instead of guessing.
Details: Code artifacts include regression, classification and clustering on uploaded CSV files, and loan amortisation and WACC calculators. Template artifacts (stored answers, such as an internal expense policy) are created, edited, published and versioned in an admin area without code changes. Every reply shows its cost next to what an "LLM answers everything" chatbot would have paid, and a dashboard tracks token usage, spend, savings, escalation rate and response times.
Result: Reduced LLM token cost by 70%.
Tags: Python, FastAPI, OpenAI API, scikit-learn, pandas, React, TypeScript
