import re
from collections import Counter

# General English stop words plus low-information scholarly boilerplate.
STOP_WORDS = set("""a an the and or but if then else when at by for with about against between into through during before after above below to from up down in out on off over under again further once here there when where why how all any both each few more most other some such no nor not only own same so than too very can will just should now is am are was were be been being have has had do does did having of as it its this that these those i me my we our you your he she they them their what which who whom whose may might must could would also paper study studies result results method methods approach approaches using use used based show shows shown presents presented propose proposed find found report reports""".split())
PRESERVE_PHRASES = [
    "large language model", "large language models", "language model", "language models",
    "reinforcement learning from human feedback", "human feedback", "preference model",
    "preference optimization", "direct preference optimization", "vision language model",
    "vision-language model", "multi turn", "multi-turn", "user belief", "user beliefs",
    "factual accuracy", "truthfulness", "model alignment", "AI alignment", "social sycophancy",
]
STRONG_AI_TERMS = {"ai", "artificial", "intelligence", "llm", "llms", "chatbot", "chatbots", "transformer", "transformers", "rlhf", "generative", "multimodal", "prompt", "prompts"}
AI_TERMS = {
    "ai", "artificial", "intelligence", "llm", "llms", "language", "model", "models",
    "chatbot", "chatbots", "transformer", "transformers", "rlhf", "alignment", "prompt",
    "prompts", "preference", "fine", "tuning", "training", "inference", "generative",
    "multimodal", "vision", "dialogue", "dialogues", "assistant", "assistants", "agent", "agents",
}
OFF_TOPIC_TERMS = {
    "neuroscience", "neural", "brain", "cortical", "neuron", "neuronal", "clinical",
    "patient", "patients", "psychiatric", "psychology", "psychological", "human", "humans",
    "social network", "political", "politics", "adolescent", "adolescents",
}
CORE_TERMS = {
    "sycophancy", "sycophantic", "sycophant", "agreeableness", "agreement", "flattery",
    "flattering", "deference", "conformity", "conform", "stance", "belief", "beliefs",
    "truthfulness", "truthful", "factuality", "honesty", "user", "pressure", "persuasion",
}


def normalize(text: str) -> str:
    text = (text or "").lower().replace("–", "-").replace("—", "-")
    text = re.sub(r"https?://\S+", " ", text)
    text = re.sub(r"[^a-z0-9+\-\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def tokenize(text: str, remove_stopwords: bool = True) -> list[str]:
    normalized = normalize(text)
    tokens = re.findall(r"[a-z][a-z0-9+\-]*|\d{4}", normalized)
    if not remove_stopwords:
        return tokens
    return [t for t in tokens if t not in STOP_WORDS and len(t) > 1]


def content_words(text: str, limit: int = 18) -> list[str]:
    counts = Counter(tokenize(text))
    for term in CORE_TERMS | AI_TERMS:
        if term in counts:
            counts[term] *= 1.15
    return [w for w, _ in counts.most_common(limit)]


def phrases_in(text: str) -> list[str]:
    n = normalize(text)
    return [p for p in PRESERVE_PHRASES if normalize(p) in n]


def domain_signals(text: str) -> tuple[int, int, list[str], list[str]]:
    n = normalize(text)
    toks = set(tokenize(n, remove_stopwords=False))
    ai = sorted(t for t in AI_TERMS if t in toks)
    off = sorted(t for t in OFF_TOPIC_TERMS if t in toks)
    # Human/neuroscience signals are only penalized when AI/model evidence is absent.
    return len(ai), len(off), ai, off
