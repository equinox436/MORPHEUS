import test from "node:test";
import assert from "node:assert/strict";
import { splitConfirm } from "./confirm.js";

test("trailing do-it is stripped and confirms", () => {
  assert.deepEqual(splitConfirm("open youtube do it"), { body: "open youtube", confirm: true });
  assert.deepEqual(splitConfirm("go to wikipedia, yes"), { body: "go to wikipedia", confirm: true });
  assert.deepEqual(splitConfirm("search morpheus please do it"), {
    body: "search morpheus",
    confirm: true,
  });
});

test("a bare phrase confirms whatever is on screen", () => {
  assert.deepEqual(splitConfirm("do it"), { body: "", confirm: true });
  assert.deepEqual(splitConfirm("please do it."), { body: "", confirm: true });
  assert.deepEqual(splitConfirm("do it morpheus"), { body: "", confirm: true });
  assert.deepEqual(splitConfirm("yes"), { body: "", confirm: true });
  assert.deepEqual(splitConfirm("morpheus do it"), { body: "", confirm: true });
});

test("ordinary commands are untouched", () => {
  for (const text of [
    "open the Downloads folder",
    "how are you",
    "undo it",
    "how do I do it",
    "send it to my email", // phrase is not at the end
    "",
  ]) {
    const { body, confirm } = splitConfirm(text);
    assert.equal(confirm, false, `${text} must not confirm`);
    assert.equal(body, text.trim());
  }
});

test("a dangling command verb is not a confirmation", () => {
  assert.deepEqual(splitConfirm("type do it"), { body: "type do it", confirm: false });
  assert.deepEqual(splitConfirm("click do it"), { body: "click do it", confirm: false });
});
