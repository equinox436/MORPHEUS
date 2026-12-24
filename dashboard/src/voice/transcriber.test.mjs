import assert from "node:assert/strict";
import { test } from "node:test";
import { createTranscriber } from "./transcriber.js";

// Shaped like Chrome's SpeechRecognitionResult (array of alternatives + flag).
const res = (transcript, isFinal) => Object.assign([{ transcript }], { isFinal });
const list = (...results) => results;

test("interim then final lands the utterance", () => {
  const tr = createTranscriber();
  assert.equal(tr.feed(list(res("hel", false)), 0), "hel");
  assert.equal(tr.feed(list(res("hello", true)), 0), "hello");
  assert.equal(tr.text(), "hello");
});

test("an empty event never erases what was heard (the wipe bug)", () => {
  const tr = createTranscriber();
  tr.feed(list(res("hello", true)), 0);
  // Chrome resets the live list mid-session: no results at all.
  assert.equal(tr.feed(list(), 0), "hello");
  assert.equal(tr.feed(list(res("", true)), 0), "hello");
  assert.equal(tr.text(), "hello");
});

test("a result that turns final is not counted twice", () => {
  const tr = createTranscriber();
  tr.feed(list(res("open the", false)), 0);
  // Same slot flips to final; nothing else changes.
  assert.equal(tr.feed(list(res("open the", true)), 0), "open the");
  assert.equal(tr.text(), "open the");
});

test("interim is replaced, not appended", () => {
  const tr = createTranscriber();
  tr.feed(list(res("down", false)), 0);
  tr.feed(list(res("downloads", false)), 0);
  assert.equal(tr.text(), "downloads");
});

test("multiple finals join into one command", () => {
  const tr = createTranscriber();
  tr.feed(list(res("open the", true)), 0);
  tr.feed(list(res("open the", true), res("downloads folder", true)), 1);
  assert.equal(tr.text(), "open the downloads folder");
});

test("resultIndex skips already-processed finals", () => {
  const tr = createTranscriber();
  tr.feed(list(res("hello", true), res("there", false)), 0);
  // Second event: only index 1 changed (it became final).
  assert.equal(tr.feed(list(res("hello", true), res("there", true)), 1), "hello there");
  assert.equal(tr.text(), "hello there");
});

test("a reset list with new speech keeps old finals and adds new words", () => {
  const tr = createTranscriber();
  tr.feed(list(res("hello", true)), 0);
  // Internal restart: fresh list, new utterance only.
  tr.feed(list(res("world", false)), 0);
  assert.equal(tr.text(), "hello world");
});

test("empty transcripts are ignored", () => {
  const tr = createTranscriber();
  assert.equal(tr.feed(list(res("", false)), 0), "");
  assert.equal(tr.feed(list(res("  ", true)), 0), "");
  assert.equal(tr.text(), "");
});
