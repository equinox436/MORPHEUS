import assert from "node:assert/strict";
import { test } from "node:test";
import { cleanSpeech, pickVoice } from "./speak.js";

const v = (name, lang) => ({ name, lang });

test("prefers a deep male English voice", () => {
  const voices = [v("Microsoft Zira", "en-US"), v("Google UK English Male", "en-GB"), v("Microsoft Huihui", "zh-CN")];
  assert.equal(pickVoice(voices).name, "Google UK English Male");
});

test("falls back through male names to any en voice", () => {
  assert.equal(pickVoice([v("Microsoft David Desktop", "en-US"), v("Google US English", "en-US")]).name, "Microsoft David Desktop");
  assert.equal(pickVoice([v("Google US English", "en-US")]).name, "Google US English");
  assert.equal(pickVoice([v("Samantha", "en-US")]).name, "Samantha");
});

test("non-English-only sets return null (caller keeps the default voice)", () => {
  assert.equal(pickVoice([v("Microsoft Huihui", "zh-CN")]), null);
  assert.equal(pickVoice([]), null);
  assert.equal(pickVoice(undefined), null);
});

test("cleanSpeech strips HUD glyphs but keeps the message", () => {
  assert.equal(cleanSpeech("▸ open the downloads folder"), "open the downloads folder");
  assert.equal(cleanSpeech("✓ done: opened Downloads"), "done: opened Downloads");
  assert.equal(cleanSpeech("✗ boom"), "boom");
  assert.equal(cleanSpeech("hello"), "hello");
  assert.equal(cleanSpeech(""), "");
});
