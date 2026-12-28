---
id: briefdesk
type: project
section: Projects
title: BriefDesk, a multi-agent legal RAG system
url: /projects#briefdesk
order: 50
updated: 2026-12-28
---

## BriefDesk, a multi-agent legal RAG system
Context: Freelance client project (2026). Live demo: https://briefdesk-demo-5tgffopoiq-el.a.run.app
Description: A multi-agent RAG system with MCP for legal hearing preparation. It turns case papers into a cited hearing pack for lawyers.
Details: A custom agent harness on LangChain sets tool limits and context budgets, and recovers after a restart. The RAG pipeline uses hybrid search and reranking in Qdrant for 2000+ judgments. An MCP server gives the agents search and verification tools. Runs are traced in Langfuse, and it is deployed on GCP Cloud Run.
Result: Its verifier reached 99% accuracy on 4000+ quote checks.
Tags: Python, Multi-agent, RAG, MCP, LangChain, Qdrant, Langfuse, GCP Cloud Run
