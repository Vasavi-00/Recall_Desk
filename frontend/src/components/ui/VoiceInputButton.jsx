import React, { useEffect, useRef, useState } from "react";
import { Loader2, Mic, Square } from "lucide-react";
import { api } from "../../api/client";

const SPEECH_LANGS = [
  { code: "en-IN", short: "EN", label: "English" },
  { code: "te-IN", short: "TE", label: "తెలుగు" },
];

function blobToBase64(blob) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onloadend = () => {
      const res = typeof reader.result === "string" ? reader.result : "";
      resolve(res.split(",", 2)[1] || res);
    };
    reader.onerror = () => reject(new Error("Could not read recorded audio"));
    reader.readAsDataURL(blob);
  });
}

export function VoiceInputButton({
  disabled = false,
  enableServerFallback = true,
  onTranscript,
  onInterimText,
  onError,
}) {
  const [speechLang, setSpeechLang] = useState(() => {
    if (typeof window === "undefined") return "en-IN";
    return localStorage.getItem("rd_voice_lang") || "en-IN";
  });
  const [listening, setListening] = useState(false);
  const [transcribing, setTranscribing] = useState(false);
  const [mode, setMode] = useState("idle"); // idle | browser | recorder

  const recognitionRef = useRef(null);
  const mediaRecorderRef = useRef(null);
  const mediaStreamRef = useRef(null);
  const audioChunksRef = useRef([]);
  const finalSegmentsRef = useRef([]);

  useEffect(() => {
    return () => {
      try {
        recognitionRef.current?.abort?.();
      } catch {}
      try {
        mediaRecorderRef.current?.stop?.();
      } catch {}
      if (mediaStreamRef.current) {
        mediaStreamRef.current.getTracks().forEach((t) => t.stop());
      }
    };
  }, []);

  function updateLang(code) {
    setSpeechLang(code);
    if (typeof window !== "undefined") {
      localStorage.setItem("rd_voice_lang", code);
    }
  }

  function releaseMediaStream() {
    if (mediaStreamRef.current) {
      mediaStreamRef.current.getTracks().forEach((t) => t.stop());
      mediaStreamRef.current = null;
    }
  }

  async function startRecorderFallback() {
    if (!enableServerFallback) {
      if (onError) {
        onError("Voice dictation is not supported in this browser for guest mode. Try Chrome/Edge or sign in to use server transcription.");
      }
      return;
    }
    if (!navigator?.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
      if (onError) onError("Microphone recording is unavailable in this browser.");
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      mediaStreamRef.current = stream;
      audioChunksRef.current = [];
      const mimeType = MediaRecorder.isTypeSupported("audio/webm;codecs=opus")
        ? "audio/webm;codecs=opus"
        : MediaRecorder.isTypeSupported("audio/webm")
        ? "audio/webm"
        : "";
      const recorder = mimeType ? new MediaRecorder(stream, { mimeType }) : new MediaRecorder(stream);
      mediaRecorderRef.current = recorder;

      recorder.ondataavailable = (ev) => {
        if (ev.data && ev.data.size > 0) audioChunksRef.current.push(ev.data);
      };

      recorder.onstop = async () => {
        setListening(false);
        setMode("idle");
        const chunks = audioChunksRef.current;
        const usedMime = recorder.mimeType || "audio/webm";
        releaseMediaStream();
        if (!chunks || chunks.length === 0) return;

        const blob = new Blob(chunks, { type: usedMime });
        setTranscribing(true);
        if (onInterimText) onInterimText("Transcribing audio...");
        try {
          const b64 = await blobToBase64(blob);
          const res = await api.transcribeAudio({
            audio_base64: b64,
            mime_type: usedMime,
            language: speechLang,
          });
          if (res?.text && onTranscript) {
            onTranscript(res.text);
          } else if (onError) {
            onError("No speech detected in recording. Please try speaking closer to the microphone.");
          }
        } catch (err) {
          if (onError) onError(err?.message || "Voice transcription failed.");
        } finally {
          setTranscribing(false);
          if (onInterimText) onInterimText("");
        }
      };

      recorder.start();
      setMode("recorder");
      setListening(true);
      if (onInterimText) {
        const currentLabel = SPEECH_LANGS.find((l) => l.code === speechLang)?.label || speechLang;
        onInterimText(`Recording (${currentLabel})... click Stop when done`);
      }
    } catch (err) {
      releaseMediaStream();
      if (onError) {
        onError(
          err?.name === "NotAllowedError"
            ? "Microphone permission was denied. Please allow mic access in your browser."
            : err?.message || "Could not access microphone."
        );
      }
    }
  }

  function startBrowserRecognition() {
    const SpeechRec = typeof window !== "undefined" && (window.SpeechRecognition || window.webkitSpeechRecognition);
    if (!SpeechRec) {
      startRecorderFallback();
      return;
    }

    try {
      const rec = new SpeechRec();
      rec.lang = speechLang;
      rec.interimResults = true;
      rec.continuous = true;
      finalSegmentsRef.current = [];
      let fallbackTriggered = false;

      rec.onstart = () => {
        setMode("browser");
        setListening(true);
        if (onInterimText) {
          const currentLabel = SPEECH_LANGS.find((l) => l.code === speechLang)?.label || speechLang;
          onInterimText(`Listening (${currentLabel})...`);
        }
      };

      rec.onresult = (event) => {
        let interim = "";
        for (let i = event.resultIndex; i < event.results.length; i++) {
          const piece = event.results[i][0]?.transcript || "";
          if (event.results[i].isFinal) {
            const clean = piece.trim();
            if (clean) {
              finalSegmentsRef.current.push(clean);
              if (onTranscript) onTranscript(clean);
            }
          } else {
            interim += piece;
          }
        }
        if (onInterimText) {
          onInterimText(interim.trim() ? `Listening: ${interim.trim()}` : "Listening...");
        }
      };

      rec.onerror = (event) => {
        const errCode = event?.error || "";
        if ((errCode === "network" || errCode === "service-not-allowed") && enableServerFallback && !fallbackTriggered) {
          fallbackTriggered = true;
          setListening(false);
          setMode("idle");
          startRecorderFallback();
          return;
        }
        if (errCode !== "aborted" && errCode !== "no-speech" && onError) {
          onError(
            errCode === "not-allowed"
              ? "Microphone permission denied. Allow microphone access in browser settings."
              : `Voice input error: ${errCode}`
          );
        }
        setListening(false);
        setMode("idle");
        if (onInterimText) onInterimText("");
      };

      rec.onend = () => {
        if (!fallbackTriggered) {
          setListening(false);
          setMode("idle");
          if (onInterimText) onInterimText("");
        }
      };

      recognitionRef.current = rec;
      rec.start();
    } catch {
      startRecorderFallback();
    }
  }

  function handleToggleMic() {
    if (disabled || transcribing) return;
    if (listening) {
      if (mode === "browser") {
        try {
          recognitionRef.current?.stop?.();
        } catch {}
      } else if (mode === "recorder") {
        try {
          mediaRecorderRef.current?.stop?.();
        } catch {}
      }
      return;
    }
    startBrowserRecognition();
  }

  return (
    <div className="voice-control-group" role="group" aria-label="Voice input controls">
      <button
        type="button"
        className={`composer-pill-btn voice-mic-btn ${listening ? "recording" : ""}`}
        disabled={disabled || transcribing}
        onClick={handleToggleMic}
        title={listening ? "Stop voice input" : "Speak in English or Telugu"}
        aria-label={listening ? "Stop voice input" : "Start voice input"}
      >
        {transcribing ? (
          <Loader2 size={12} className="spin" />
        ) : listening ? (
          <Square size={11} />
        ) : (
          <Mic size={12} />
        )}
        <span>{transcribing ? "Transcribing..." : listening ? "Stop mic" : "Voice"}</span>
      </button>
      <div className="voice-lang-switch" aria-label="Voice recognition language">
        {SPEECH_LANGS.map((l) => (
          <button
            key={l.code}
            type="button"
            disabled={disabled || listening || transcribing}
            className={`voice-lang-btn ${speechLang === l.code ? "active" : ""}`}
            onClick={() => updateLang(l.code)}
            title={`Voice input language: ${l.label}`}
          >
            {l.short}
          </button>
        ))}
      </div>
    </div>
  );
}

