# Research behind the trainer

Results of the pilot of November 2026. Its code is under the git tag `proef` (`git show proef:README.md`). The complete
report in Dutch, with the instructions for the pilot:
[ONDERZOEK.md](https://github.com/bvweerd/svenska_sprak_igenkanning/blob/54d574a/ONDERZOEK.md).

## Score

A raw score from 0 to 100 consists of:

- 50% phones: per recogniser 1 − PER, divided by what a native speaker reaches with that model. The Swedish model counts
  for 75%, the espeak model for 25%;
- 30% understood: 1 − WER of Whisper, with its confidence per word;
- 20% chosen variant (MFA), only for the words in `app/services/mfa/variants.tsv`.

It is placed on a scale with two fixed points, frozen in `app/calibration/`:

- **0**: Swedish sentences read with Dutch pronunciation rules (espeak-ng `nl`);
- **100**: the median of 40 sentences by native speakers (FLEURS, Google, CC BY 4.0).

"Als een moedertaalspreker" starts at the 25th percentile of the native speakers. A milder version put a clear Dutch
accent within the native range in 1 of 5 sentences. The Swedish model really hears an accent (AUC 0.96), the espeak
model hardly (0.64). Whisper understands accented speech well, so understandable is not the same as sounding Swedish.
The score is an indication: the native speakers read other sentences than you.

The calibration belongs to exactly these models and to this way of cleaning the audio. Changing either means
calibrating again.

## Remarks per word

- Real speakers deviate from the dictionary all the time. Which deviations are normal was learned from native speakers
  (`phone_variants.json`). In a check with a native Dutch speaker, 55% of the words got a remark before that.
- With the present limit (score < 0.6), 18% of the words of native speakers get a remark, and 35% with a Dutch accent.
- Vowels that differ only in length or openness are "let op" at most.

## Tips

The most reliable first: what Whisper understood differently, then a wrong variant according to MFA, then phones.

- Whisper is a language model and guesses a likelier word (*sjön* → "kön") even when the sounds were right. So its tip
  only counts when neither phone recogniser thought the word was right.
- A phone tip is dropped when the espeak model did hear the expected phone.
- Names are skipped (Wilma → "Vilma" is spelling), and so are short function words, which are reduced in normal speech.
- The price: some real errors are missed, such as a deliberately hard *sk*.
- Single words are not practised: without a sentence Whisper and the recognisers are unreliable (*sju* became "Ja").

## Recording

- The phone recognisers are very sensitive to noise. Swedish fragments with noise as loud as the voice went from 27% to
  71% phone errors, and noise filters did not help. The same sentence with a headset went from score 0 to 100. That is
  why the page asks for the microphone and shows its level.
- A microphone can pop when it switches on. The page waits 0.7 s, and a pop at the start is cut off.
- MFA's word limits are a few hundredths of a second off, so the page moves them outwards, up to 30 ms, to the quietest
  moment.

## Example voice

Words with *sj* or *tj* that Whisper understood, out of 23 in 14 sentences:

| Voice | Understood | WER |
|---|---|---|
| **MMS** (in use) | **20** | 0.10 |
| Piper sv_SE-lisa | 12 | 0.11 |
| Piper sv_SE-nst | 10 | 0.14 |
| Piper sv_SE-alma | 8 | 0.16 |

MMS ignores punctuation and makes very short input almost silent, so clauses are spoken separately and joined with
pauses. Better voices are too slow without a GPU: Sten-TTS-1.7B needs about 45 s per second of speech, Chatterbox
Multilingual minutes per short sentence.

## Tried and not used

- **GOP** (goodness of pronunciation) with MFA. As a total score it hardly separates native speakers from a Dutch accent
  (AUC 0.66 against 0.98 for the present score), because it reacts to microphone and room. Per recording, without
  adapting to the speaker, it did not recognise the *sj* sound of native speakers in 83% of the cases.
- **Pitch and vowel length**: measured in the pilot, not used by the trainer.
- **More threads than cores**: 16 threads on 2 cores took 62 s instead of about 15 s.

## Decisions

- Home network only, no login, no backup, non-commercial use.
- One analysis at a time and the models one after the other, with fixed memory limits: Home Assistant runs on the same
  server.
- Files instead of a database: one `index.json` per user.
- Digits become words, because the example voice cannot read digits. Dialogues are read as a whole, without the names of
  the speakers.
