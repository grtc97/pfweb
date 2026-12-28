---
id: portfolio-ai-assistant
type: project
section: Projects
title: This portfolio website and its AI assistant
url: /projects#portfolio-ai-assistant
order: 53
updated: 2026-12-18
---

## This portfolio website and its AI assistant
Context: Personal project. Code: https://github.com/grtc97/pfweb
Description: Ganesh's portfolio website, with a React and TypeScript front end and this AI assistant: a retrieval-augmented generation (RAG) chatbot backed by a Python FastAPI service. It answers visitors' questions from Ganesh's portfolio content, cites its sources and streams the answer. The site also has a contact form and is deployed on Vercel (front end) and Render (back end).
Details: Retrieval is hybrid: dense OpenAI embeddings and BM25 keyword vectors in Qdrant Cloud, fused with Reciprocal Rank Fusion, so both meaning and exact names are matched. Each index build is a new versioned collection that must pass a retrieval eval before it is released, and rollback is one command; only new or edited content is re-embedded, by a GitHub Actions job. If retrieval is slow or down, the chatbot answers from the full content instead, and off-topic or prompt-injection questions get a fixed reply without calling the model. A daily token budget and rate limits are kept in Upstash Redis, and requests are traced in Langfuse.
Evaluation: A 154-question golden set, scored by rule checks and an LLM judge, compares RAG with a full-content baseline. RAG passed 96% of cases with 99% faithfulness and used about 35% fewer tokens per answer; retrieval reached hit@5 of 1.00 and MRR of 0.94.
Tags: React, TypeScript, FastAPI, OpenAI API, RAG, Qdrant, Redis, Langfuse, GitHub Actions, Vercel, Render
