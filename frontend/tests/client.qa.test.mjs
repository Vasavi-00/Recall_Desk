import test from "node:test";
import assert from "node:assert/strict";
import { api, configureApiAuth } from "../src/api/client.js";
import { formatAttachmentsForPrompt, processAttachmentFiles } from "../src/utils/attachments.js";

function makeStreamBody(chunks) {
  const encoder = new TextEncoder();
  return new ReadableStream({
    start(controller) {
      for (const chunk of chunks) {
        controller.enqueue(encoder.encode(chunk));
      }
      controller.close();
    },
  });
}

test("QA-FE-01: streamChatMessage parses status, delta, replace, and trailing done buffer with idempotency_key", async () => {
  const calls = [];
  let token = "jwt_tok_123";
  configureApiAuth({ getToken: () => token, onUnauthorized: () => {} });

  const origFetch = globalThis.fetch;
  globalThis.fetch = async (url, init) => {
    calls.push({ url, init });
    return new Response(
      makeStreamBody([
        'data: {"type":"status","message":"Thinking..."}\n\n',
        'data: {"type":"delta","text":"Hello "}\n\n',
        'data: {"type":"delta","text":"Sarah"}\n\n',
        'data: {"type":"replace","text":"Hello Sarah!"}\n\n',
        // Intentionally omit trailing \n\n to verify buffer flush fix
        'data: {"type":"done","response":{"message_id":"msg_1","customer_message":"Hello Sarah!"}}',
      ]),
      { status: 200, headers: { "Content-Type": "text/event-stream" } }
    );
  };

  try {
    const statuses = [];
    let text = "";
    const res = await api.streamChatMessage(
      { message: "Hi", idempotency_key: "idem_fe_1" },
      {
        onStatus: (ev) => statuses.push(ev.message),
        onDelta: (d) => {
          text += d;
        },
        onReplace: (full) => {
          text = full;
        },
      }
    );

    assert.equal(calls.length, 1);
    assert.equal(calls[0].url, "/api/chat/message/stream");
    assert.equal(calls[0].init.headers.Authorization, "Bearer jwt_tok_123");
    assert.equal(JSON.parse(calls[0].init.body).idempotency_key, "idem_fe_1");
    assert.deepEqual(statuses, ["Thinking..."]);
    assert.equal(text, "Hello Sarah!");
    assert.equal(res.message_id, "msg_1");
  } finally {
    globalThis.fetch = origFetch;
  }
});

test("QA-FE-02: streamChatMessage surfaces server error frame cleanly", async () => {
  const origFetch = globalThis.fetch;
  globalThis.fetch = async () =>
    new Response(
      makeStreamBody(['data: {"type":"error","detail":"LLM service temporarily unavailable"}\n\n']),
      { status: 200 }
    );

  try {
    await assert.rejects(
      () => api.streamChatMessage({ message: "Help" }),
      /LLM service temporarily unavailable/
    );
  } finally {
    globalThis.fetch = origFetch;
  }
});

test("QA-FE-03: streamRealtimeEvents passes after_id on reconnect and handles 401 cleanly", async () => {
  let unauthorizedCalled = false;
  configureApiAuth({ getToken: () => "tok_rt", onUnauthorized: () => { unauthorizedCalled = true; } });
  const origFetch = globalThis.fetch;

  const seenUrls = [];
  const received = [];
  globalThis.fetch = async (url) => {
    seenUrls.push(url);
    return new Response(
      makeStreamBody(['id: evt_9\nevent: agent.connected\ndata: {"id":"evt_9","type":"agent.connected","data":{"agent_name":"Maya"}}\n\n']),
      { status: 200 }
    );
  };

  try {
    let opened = false;
    let disconnected = false;
    await api.streamRealtimeEvents({
      afterId: "evt_8",
      onOpen: () => { opened = true; },
      onEvent: (ev) => received.push(ev),
      onError: () => { disconnected = true; },
    });
    assert.equal(opened, true);
    assert.equal(disconnected, true);
    assert.equal(seenUrls[0], "/api/events/stream?after_id=evt_8");
    assert.equal(received.length, 1);
    assert.equal(received[0].type, "agent.connected");
    assert.equal(unauthorizedCalled, false);

    // Verify 401 triggers unauthorizedHandler
    globalThis.fetch = async () => new Response("Unauthorized", { status: 401 });
    await assert.rejects(() => api.streamRealtimeEvents({ afterId: "" }), /SSE connection failed \(401\)/);
    assert.equal(unauthorizedCalled, true);
  } finally {
    globalThis.fetch = origFetch;
  }
});

test("QA-FE-04: dashboard and intelligence API client methods pass exact query parameters", async () => {
  const seen = [];
  const origFetch = globalThis.fetch;
  globalThis.fetch = async (url, init) => {
    seen.push({ url, method: init.method, body: init.body });
    return new Response(JSON.stringify({ ok: true }), { status: 200 });
  };

  try {
    await api.getWorkspaceOverview(7);
    await api.listPromises({ customerId: "cust_1", status: "OVERDUE" });
    await api.simulateActions({ customerId: "cust_1", issueText: "login error" });
    await api.createEscalation({ conversation_id: "conv_1", reason: "Need specialist" });
    await api.listKnowledge({ q: "OAuth", category: "authentication" });
    await api.transcribeAudio({ audio_base64: "AAAA", mime_type: "audio/webm", language: "te-IN" });

    assert.equal(seen[0].url, "/api/analytics/workspace-overview?days=7");
    assert.equal(seen[1].url, "/api/promises?customer_id=cust_1&status=OVERDUE");
    assert.equal(seen[2].url, "/api/simulator/evaluate?customer_id=cust_1&issue_text=login+error");
    assert.equal(seen[3].method, "POST");
    assert.equal(seen[4].url, "/api/knowledge?q=OAuth&category=authentication");
    assert.equal(seen[5].url, "/api/chat/transcribe");
    assert.equal(seen[5].method, "POST");
  } finally {
    globalThis.fetch = origFetch;
  }
});

test("QA-FE-05: processAttachmentFiles & formatAttachmentsForPrompt support images, files, and folders", async () => {
  const imgFile = { name: "screenshot.png", size: 2048, type: "image/png" };
  const logFile = {
    name: "app-error.log",
    size: 48,
    type: "text/plain",
    text: async () => "ERROR 500 at /oauth/token",
  };
  const folderFiles = [
    { name: "crash.log", webkitRelativePath: "logs/crash.log", size: 30, type: "text/plain", text: async () => "NullPointerException" },
    { name: "trace.bin", webkitRelativePath: "logs/trace.bin", size: 512, type: "application/octet-stream" },
  ];

  const imgs = await processAttachmentFiles([imgFile], "image");
  const files = await processAttachmentFiles([logFile], "file");
  const folders = await processAttachmentFiles(folderFiles, "folder");

  assert.equal(imgs[0].kind, "image");
  assert.equal(imgs[0].name, "screenshot.png");
  assert.equal(files[0].kind, "file");
  assert.match(files[0].snippet, /ERROR 500/);
  assert.equal(folders[0].kind, "folder");
  assert.equal(folders[0].name, "logs");
  assert.equal(folders[0].fileCount, 2);

  const promptText = formatAttachmentsForPrompt([...imgs, ...files, ...folders]);
  assert.match(promptText, /Attached Image: screenshot\.png/);
  assert.match(promptText, /Attached File: app-error\.log/);
  assert.match(promptText, /Attached Folder: logs \| 2 file\(s\)/);
});

test("QA-FE-06: HTML or 405 static-host API responses surface clear backend configuration error", async () => {
  const origFetch = globalThis.fetch;
  try {
    globalThis.fetch = async () =>
      new Response("<!doctype html><html><body>SPA</body></html>", {
        status: 200,
        headers: { "Content-Type": "text/html; charset=utf-8" },
      });
    await assert.rejects(() => api.health(), /Backend API is not connected/);

    globalThis.fetch = async () => new Response("Method Not Allowed", { status: 405 });
    await assert.rejects(
      () => api.login({ email: "sarah.lee@example.com", password: "demo" }),
      /VITE_API_BASE_URL/
    );
  } finally {
    globalThis.fetch = origFetch;
  }
});
