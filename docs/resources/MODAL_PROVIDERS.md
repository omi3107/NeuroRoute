## **1. Free model providers by input type**

| Input type          | Free provider / model                                                                                         | Usage in NeuroRoute                                                                  |
| ------------------- | ------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------ |
| **Text**            | [Google Gemini API](https://ai.google.dev/gemini-api/docs/pricing?utm_source=chatgpt.com) – Gemini Flash-Lite | Simple queries, request classification and complexity estimation.                    |
| **Text**            | [Groq](https://console.groq.com/?utm_source=chatgpt.com) – GPT-OSS 20B / 120B                                 | Fast text generation, reasoning and response verification.                           |
| **Text**            | [OpenRouter](https://openrouter.ai/collections/free-models/?utm_source=chatgpt.com) – free models             | Alternative models for routing and fallback when another provider reaches its limit. |
| **Images**          | Google Gemini API – Flash models                                                                              | Understand screenshots, diagrams, charts and photographs.                            |
| **Images**          | [OpenRouter](https://openrouter.ai/openrouter/free?utm_source=chatgpt.com) – image-capable free models        | Alternative vision model for image understanding.                                    |
| **PDF / Documents** | Google Gemini API – Flash models                                                                              | Read PDFs, understand document content, answer questions and summarize.              |
| **PDF / Documents** | [PyMuPDF](https://pymupdf.readthedocs.io/?utm_source=chatgpt.com)                                             | Extract text from ordinary PDFs locally without using an AI API.                     |
| **Audio**           | [Groq](https://console.groq.com/docs/speech-to-text?utm_source=chatgpt.com) – Whisper Large V3 / Turbo        | Convert speech recordings into text.                                                 |
| **Audio**           | Google Gemini API                                                                                             | Understand audio and process audio-based requests.                                   |
| **Video**           | Google Gemini API                                                                                             | Understand video content and answer questions about it.                              |
| **Video**           | OpenRouter – Gemma 4                                                                                          | Video understanding; its listed free model supports short video inputs.              |

## **2. Additional providers for RAG**

| Provider                                                                                         | Usage                                                        |
| ------------------------------------------------------------------------------------------------ | ------------------------------------------------------------ |
| [Google Gemini Embeddings](https://ai.google.dev/gemini-api/docs/pricing?utm_source=chatgpt.com) | Convert document chunks into embeddings for semantic search. |
| [Cohere](https://cohere.com/?utm_source=chatgpt.com)                                             | Generate embeddings and rerank retrieved document chunks.    |
| [FAISS](https://github.com/facebookresearch/faiss?utm_source=chatgpt.com)                        | Store and search embeddings locally.                         |

## **3. Additional Providers**

| Provider | Free usage | How we can use it |
| :--- | :--- | :--- |
| **NVIDIA Build** | Free API endpoints with usage limits | Text, vision, embeddings, reranking and document parsing. *(Try NVIDIA NIM APIs+1)* |
| **Cloudflare Workers AI** | 10,000 Neurons per day | Text, image understanding, speech recognition and embeddings. *(Cloudflare Workers AI docs+1)* |
| **TwelveLabs** | 600 video minutes on its Free plan | Video understanding and summarization. *(TwelveLabs)* |
| **Pinecone** | Free Starter plan; 5M embedding tokens/month | RAG, vector search and document retrieval. *(Pinecone)* |
| **Google Cloud Speech-to-Text** | 60 minutes/month | Audio transcription. *(Google Cloud)* |


