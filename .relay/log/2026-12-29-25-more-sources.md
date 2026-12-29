# #25 Add more sources so each digest stays full and varied

Agent: cursor
Date: 2026-12-29

- Did: `fetch_top` now reads HN `topstories`, `beststories`, and `newstories`, merges ids in that order, drops duplicates, and collects up to a configurable total (default 60). A list that fails to load is logged and skipped; if every list fails, the error still raises.
- Did: arXiv defaults are `max_results=200` and categories `cs.LG`, `cs.AI`, `cs.CL`, `stat.ML`, `cs.CV`.
- Did: added these feeds to `feeds.toml` after checking that each URL returned a parseable RSS or Atom feed with items: OpenAI news, Google DeepMind, Google AI, Google Research, Mistral, Apple Machine Learning, BAIR, Stanford AI Lab, NVIDIA blog, AWS Machine Learning, PyTorch, Microsoft Research, Ollama, fast.ai, Jay Alammar, Ahead of AI, Import AI, Interconnects, One Useful Thing, The Gradient, Latent Space, Sebastian Ruder's newsletter, Last Week in AI.
- Files: `src/pulse/collectors/hn.py`, `src/pulse/collectors/arxiv.py`, `feeds.toml`, `tests/collectors/test_hn.py`, `tests/collectors/test_arxiv.py`, `tests/collectors/test_rss.py`
- Tests: HN merge, dedupe, merged limit, skipped failed list, and all-lists failure; arXiv default query and `max_results`; `feeds.toml` length and uniqueness. `uv run pytest`, `ruff check`, and `ruff format --check` pass.
- Why: three digests a day need a larger pool than top HN, 50 arXiv papers, and four blogs. Reddit `r/MachineLearning` and `r/LocalLLaMA` RSS URLs returned HTTP 404 with an empty "Not Found" feed, so they were not added. The optional GitHub collector was left out: unauthenticated search is 10 requests per minute, and a new source also needs digest slots.
- Next: GitHub collector for new AI repositories, if a later issue wants that source.