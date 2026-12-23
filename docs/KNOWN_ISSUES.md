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
15. **No web access.** Iris answers from the local 4B model's knowledge (cut-off, can be wrong); it says so for news, prices, weather. Web search / a bigger free model is the next step for "answer everything".
16. **Always-on mic, no echo cancellation.** On laptop speakers Iris can hear itself; replies are ignored while it speaks and echoes of its last reply are dropped. In the 10 s follow-up window other people's speech can be taken as a question.
17. The qwen3 model stays loaded in GPU memory (about 2.9 GB of 6 GB) while Iris runs, which leaves less for games/editing. Quit Iris from the tray to free it.
18. **The name "Iris" is often misheard in real speech** (owner's log: "Alice, can you hear me?", "Is what is today's date?"). Mitigations: hotword boost for "Iris" in Parakeet beam search (mispronounced test clips 9/14 -> 11/14), start-of-sentence aliases (Alice, Aris, Ayers, Airs, Ears, Eris…), and push-to-talk (Ctrl+Alt+I). "Is …" can't be an alias without waking on every question. Needs re-checking with the owner's real voice.
19. ~~Orb grew while dragging~~ Fixed: at 125% display scaling each `setPosition` added a rounding pixel; now `setBounds` with a fixed size (verified: 188x188 physical px before and after a 40-step drag).
20. ~~"Ollama unreachable" after boot~~ Fixed in 1.0.1: Ollama's Startup shortcut had not run (it came up 26 min after login), and the warm-up stopped retrying after 10 min. Iris now launches `ollama app.exe` itself when Ollama does not answer and re-loads the model whenever it is missing.
