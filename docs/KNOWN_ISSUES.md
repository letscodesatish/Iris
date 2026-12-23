# Known issues

1. ~~Local model unusably slow~~ **Resolved 2026-12-22** (see D10). gemma4:12b measured 167 s load, about 4.7 s/token.
   Now qwen3:4b-instruct at 4K context: 100% GPU, about 42 tok/s, 0.5–2.5 s per short answer.
   **Remaining:** small-model reasoning slips. In one Hinglish test it scheduled a step for Sunday when the deadline was Friday.
   Don't trust it for plans without checking them against real dates (PREDICT module, not started).
2. **Overlay covers the primary display's work area only.** Multi-monitor is not handled yet beyond refit on display change.
3. **No real background blur** behind panels (see D8).
4. ~~Hinglish word order~~ Fixed: object-first commands in Latin and Devanagari ("notepad kholo", "नोटपैड खोलो") parse.
5. **App verification** relies on a *new* top-level window. If the app is already open and reuses its window (e.g. Chrome, VS Code), verification fails and is reported as unverified, not as success.
6. **Pending approval** is held in memory (one slot); it is lost on restart (safe direction).
7. Evidence screenshots include parts of the owner's screen; crop before sharing.
8. **Smart App Control blocks ctranslate2** (faster-whisper). Voice uses sherpa-onnx instead. Do not disable SAC to work around it.
9. **Fast-path replies are English-only.** A Hindi question ("आज मुझे क्या करना है") gets an English briefing in the English voice. The local model path already answers in the user's language.
10. ~~Voice latency over target~~ Mostly fixed: English end of speech → first audio 0.86–1.15 s (Parakeet + streaming answer), plus the 0.7 s pause Iris waits for to know you finished. Long answers keep generating while Iris speaks.
11. ~~Wake aliases include real words ("attacker")~~ Gone with the rename: "Iris" is transcribed correctly by Whisper (10/10 English test clips, two voices). Remaining aliases: "Eris", "Ires" and Devanagari spellings, start of utterance only.
13. **Hindi-pronounced "आइरिस" is unreliable on synthetic test voices**: Whisper spells it आईदिस / अएरेस / आई रेस and sometimes detects short Hindi clips as English or Tamil (non-en/hi results are now re-decoded as Hindi; looping output like "ॐ ॐ ॐ" is discarded). Saying "Iris" the English way works best. Needs a real-voice test.
12. **Voice downloads from huggingface.co were unreliable** (DNS failures/resets). `en_US-ljspeech-medium` was not obtained.
14. **Parakeet is English-only.** Hindi speech comes out as romanised gibberish ("Muj Lakta hai…"). To speak Hindi, set `STT_ENGINE` to `whisper` in `data/config.json` (less accurate for short English).
15. ~~No web access~~ Added in 1.1.0 (see 21–24).
16. **Always-on mic, no echo cancellation.** On laptop speakers Iris can hear itself; replies are ignored while it speaks and echoes of its last reply are dropped. In the 10 s follow-up window other people's speech can be taken as a question.
17. The qwen3 model stays loaded in GPU memory (about 2.9 GB of 6 GB) while Iris runs, which leaves less for games/editing. Quit Iris from the tray to free it.
18. **The name "Iris" is often misheard in real speech** (owner's log: "Alice, can you hear me?", "Is what is today's date?"). Mitigations: hotword boost for "Iris" in Parakeet beam search (mispronounced test clips 9/14 -> 11/14), start-of-sentence aliases (Alice, Aris, Ayers, Airs, Ears, Eris…), and push-to-talk (Ctrl+Alt+I). "Is …" can't be an alias without waking on every question. Needs re-checking with the owner's real voice.
19. ~~Orb grew while dragging~~ Fixed: at 125% display scaling each `setPosition` added a rounding pixel; now `setBounds` with a fixed size (verified: 188x188 physical px before and after a 40-step drag).
20. ~~"Ollama unreachable" after boot~~ Fixed in 1.0.1: Ollama's Startup shortcut had not run (it came up 26 min after login), and the warm-up stopped retrying after 10 min. Iris now launches `ollama app.exe` itself when Ollama does not answer and re-loads the model whenever it is missing.
21. **Free search sites limit how often they answer.** Brave refused after about 6 searches in a few minutes of testing, DuckDuckGo shows a bot check after a few more. A refusing site rests for 10 minutes (up to 2 hours) and Iris falls back to Wikipedia, which can't answer prices, scores or very recent news, so those answers get weaker while the others rest. Reading results pages automatically may also be against those sites' terms; for heavy or shared use, switch to an official API with a free key (Brave Search API or Tavily).
22. **A 4B model still misreads results sometimes.** Seen in testing: picking the 2008 IPL final out of a snippet about a team's history, and claiming no solar eclipse is visible in India until 2034 from incomplete results. The chat lists the sources so answers can be checked.
23. **Web answers start later**: 2–4 s to the first words in voice (Iris says "Let me check." straight away), about 3–6 s in the chat, versus about 1 s for answers from the model alone.
24. **Weather needs a place.** "What's the weather?" asks which city unless `HOME_CITY` is set in `data/config.json`. Old city names (Bangalore, Bombay, Gurgaon…) are mapped to the official ones the weather service knows.
25. **Screen reading sees text only**, in English (Windows has only en-GB/en-US OCR here): no pictures, charts, colours or layout, and no Hindi script. Small UI text is read at 2x, but expect occasional character mistakes. It reads the active window (or the one under Iris's chat), not other monitors' windows or the whole desktop, and only the first 3000 characters.
26. **Learned facts can be wrong or oddly named** (the 4B model picks subjects such as "plans" or "likes"). Check with "what do you know about me?" and fix with "correct … to …" or "forget …". Forgetting needs an on-screen approval, as before.
27. **Date maths by the 4B model is unreliable**: with exams on 15 January and today 23 December it once said "about 5 months away".
28. **Read-aloud reads only what is visible** in the window (up to 6000 characters); it can't scroll by itself yet, so scroll and ask again. Unusual layouts (two text columns, text inside images, heavy web pages with many boxes) may lose or mix parts. OCR spelling mistakes are read as they are, and symbols such as `*` and `#` are dropped from speech.
29. **On laptop speakers a long read-aloud can be interrupted by Iris's own voice** (no echo cancellation; barge-in needs 250 ms of speech). A headset avoids this.
30. **Names are often misheard by speech recognition**: in real use one family member's name was heard three different ways. Iris saves what it heard; say "correct my sister's name to …" or type it in the chat to fix it. Learned facts with the same subject replace each other (e.g. "diet: vegetarian", then "diet: mostly eats dal").
