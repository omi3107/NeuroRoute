# Existing AI Routing Systems

1. OpenRouter Auto Router
2. LiteLLM Router
3. Not Diamond
4. RouteLLM
5. FrugalGPT
6. UnifyApps Model Router

# Existing AI Routing System relevant to our use case and how they work

## 1. How OpenRouter Auto Router works

*Advanced intelligent routing*  
**Official documentation:** OpenRouter Auto · Technical documentation

OpenRouter's Auto Router uses a smaller, fast decision model to examine the incoming request before selecting the actual model.

Its approach can be understood in five steps.

```mermaid
flowchart TD
    A["User Query"] --> B["1. Filter Available Models"]
    B --> C["2. Analyze the Query (11 aspects)"]
    C --> D["3. Select Model + Reasoning Level"]
    D --> E["4. Execute Through Provider"]
    E --> F["5. Track Conversation Progress"]
    F -.->|"Subsequent turns: switch model or adjust reasoning effort"| C
```

**User Query**

1. **Filter Available Models**  
   Remove models that don't support the required capabilities or user restrictions.

2. **Analyze the Query**  
   A decision model evaluates 11 aspects, including task type, difficulty, speed requirements and whether vision or codebase understanding is needed.

3. **Select Model + Reasoning Level**  
   Consider task difficulty, benchmark performance, live prices and prompt caching.

4. **Execute Through Provider**

5. **Track Conversation Progress**  
   For subsequent turns, it considers whether the model is struggling and whether switching models or adjusting reasoning effort would help.

*GitHub+1*

### Example

**User asks:** "Explain what a neural network is."
- The decision model identifies a relatively simple educational request.
- It considers models capable of answering it.
- It selects a suitable cost-effective model.
- The selected model generates the answer.

**Now consider:** "Debug this complex codebase."
- It recognizes a coding-related request.
- It considers models suitable for codebase reasoning.
- It may select a stronger model and higher reasoning effort.

> **Important distinction:** OpenRouter's documented Auto Router primarily selects the model and reasoning effort. Its public routing design doesn't describe generating a complete custom execution graph containing arbitrary RAG, Python tools, and verification stages.

---

## 2. How LiteLLM Router works

*Configurable routing framework*  
**Official documentation:** LiteLLM routing strategies

LiteLLM has a slightly different approach.

It offers multiple ways to decide which model or deployment should handle a request.

There are two important levels.

```mermaid
flowchart TD
    A["User Query"] --> B["Level A: Sub-router (Select Model Group)"]
    B --> C["Level B: Deployment Selection (Cost / Latency / Load / Usage)"]
    C --> D["Execute Deployment"]
    D -.->|"On failure: retries, fallbacks, cooldowns"| C
```

### Level A: Sub-router — Which model group should handle the request?

LiteLLM offers different sub-router approaches:

| Router | How it makes decisions |
| :--- | :--- |
| Auto Router | Compares the query with example prompts using embeddings |
| Complexity Router | Estimates difficulty and routes simple requests to cheaper models |
| Quality Router | Maps query complexity to a suitable quality level |
| Adaptive Router | Learns from previous results which models perform best for different task types |

### Level B: Deployment selection — Which actual model deployment should run?

After selecting a model group, LiteLLM can choose a deployment based on:
- **Cost:** Select the cheaper available deployment.
- **Latency:** Select the deployment with lower recent response time.
- **Load:** Select the least busy deployment.
- **Usage:** Consider token and request limits.

It also supports retries, fallbacks and cooldowns when a deployment fails.

*LiteLLM+2*

### Example

Suppose we have three model groups:
- **Small model:** Cheap and fast.
- **Medium model:** Balanced performance.
- **Large model:** Expensive but powerful.

**A user asks:** "What is machine learning?"
- The complexity router identifies a simple request and selects the small-model group.
- If the user asks a complicated coding question, it may select the large-model group.
- Then the deployment router selects an available deployment according to its configured strategy.

> **Important distinction:** LiteLLM provides extensive routing and reliability infrastructure, but its standard routing process does not automatically mean it generates an entire task-specific computational graph.

---

## 3. How RouteLLM works

*Research-based model routing*  
**Research paper:** RouteLLM: Learning to Route LLMs with Preference Data · GitHub repository

RouteLLM follows a more research-oriented approach.

Its main idea is:

> Predict whether a cheaper model can answer the user's question well enough.

It primarily focuses on two models:
- **Strong model:** More capable but expensive.
- **Weak model:** Less capable but cheaper.

### How does it learn which one to choose?

It uses human preference data from Chatbot Arena, where people compare answers generated by different models.

The routing model learns to predict which of the two models is more likely to produce the preferred response.

*arxiv.org+1*

### Its routing process

```mermaid
flowchart TD
    A["User Query"] --> B["Trained Routing Model"]
    B --> C["Predicts probability that strong model outperforms weak model"]
    C --> D{"Compare Against Threshold"}
    D -->|"Strong model needed"| E["Use expensive model"]
    D -->|"Weak model sufficient"| F["Use cheaper model"]
    E --> G["Generate Response"]
    F --> G
```

- **User Query**
  - **Trained Routing Model**
    - Predicts the probability that the strong model will outperform the weak model
  - **Compare Against Threshold**
    - **Strong model needed:** Use expensive model
    - **Weak model sufficient:** Use cheaper model
  - **Generate Response**

The threshold controls the trade-off between answer quality and cost.

RouteLLM provides several routing algorithms, including Matrix Factorization, BERT-based classification, similarity-weighted ranking and an LLM-based classifier.

*GitHub+1*

> **Important distinction:** RouteLLM primarily decides between stronger and weaker models. It does not independently plan a complete workflow involving document retrieval, tools, multimodal processing and verification.

---

## 4. Comparison: How are they different?

| Capability | OpenRouter | LiteLLM | RouteLLM |
| :--- | :--- | :--- | :--- |
| Query complexity analysis | Yes | Yes | Learns relative model preference |
| Dynamic model selection | Yes | Yes | Yes |
| Cost optimization | Yes | Yes | Yes |
| Latency optimization | Yes | Yes | Not its primary focus |
| Learning from previous results | Session signals | Adaptive routing | Trained preference data |
| RAG/tool graph generation | Not documented as a core routing feature | Not a standard sub-router feature | No |
| Confidence-based verification | Not a documented core stage | Not a standard routing stage | No |
| Automatic escalation | Model switching in agent sessions | Retries and fallbacks | Model choice at request time |
