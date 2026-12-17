import React, { useEffect, useRef, useState } from "react";
import { FileText, FolderUp, Image as ImageIcon, Paperclip, X } from "lucide-react";
import { formatAttachmentsForPrompt, formatBytes, processAttachmentFiles } from "../../utils/attachments";

export { formatAttachmentsForPrompt, formatBytes, processAttachmentFiles };

export function AttachmentChipList({ attachments = [], onRemove }) {
  if (!attachments.length) return null;
  return (
    <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginBottom: 6 }}>
      {attachments.map((att) => (
        <div
          key={att.id}
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: 6,
            padding: "4px 8px",
            borderRadius: 8,
            border: "1px solid var(--border-strong)",
            background: "var(--surface-panel)",
            fontSize: "0.76rem",
            maxWidth: 230,
          }}
        >
          {att.kind === "image" && att.previewUrl ? (
            <img
              src={att.previewUrl}
              alt={att.name}
              style={{ width: 20, height: 20, borderRadius: 4, objectFit: "cover", flexShrink: 0 }}
            />
          ) : att.kind === "folder" ? (
            <FolderUp size={14} color="var(--accent)" style={{ flexShrink: 0 }} />
          ) : att.kind === "image" ? (
            <ImageIcon size={14} color="var(--accent)" style={{ flexShrink: 0 }} />
          ) : (
            <FileText size={14} color="var(--accent)" style={{ flexShrink: 0 }} />
          )}
          <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", fontWeight: 600 }}>
            {att.name}
          </span>
          <span style={{ color: "var(--text-muted)", flexShrink: 0 }}>
            {att.kind === "folder" ? `${att.fileCount} files` : formatBytes(att.size)}
          </span>
          {onRemove && (
            <button
              type="button"
              onClick={() => onRemove(att.id)}
              aria-label={`Remove ${att.name}`}
              style={{
                border: "none",
                background: "transparent",
                color: "var(--text-muted)",
                cursor: "pointer",
                padding: 0,
                display: "inline-flex",
              }}
            >
              <X size={13} />
            </button>
          )}
        </div>
      ))}
    </div>
  );
}

export function AttachmentPicker({
  onAttach,
  disabled = false,
  align = "left",
  direction = "up",
  compact = false,
  label = "Attach",
}) {
  const [open, setOpen] = useState(false);
  const wrapRef = useRef(null);
  const imgInputRef = useRef(null);
  const fileInputRef = useRef(null);
  const folderInputRef = useRef(null);

  useEffect(() => {
    if (folderInputRef.current) {
      folderInputRef.current.setAttribute("webkitdirectory", "");
      folderInputRef.current.setAttribute("directory", "");
    }
  }, []);

  useEffect(() => {
    if (!open) return undefined;
    const onDocClick = (e) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target)) {
        setOpen(false);
      }
    };
    document.addEventListener("mousedown", onDocClick);
    return () => document.removeEventListener("mousedown", onDocClick);
  }, [open]);

  async function handlePicked(e, kind) {
    const fileList = e.target.files;
    e.target.value = "";
    setOpen(false);
    if (!fileList || fileList.length === 0) return;
    const items = await processAttachmentFiles(fileList, kind);
    if (items.length > 0 && onAttach) {
      onAttach(items);
    }
  }

  const menuStyle = {
    position: "absolute",
    ...(direction === "down" ? { top: "calc(100% + 6px)" } : { bottom: "calc(100% + 6px)" }),
    ...(align === "right" ? { right: 0 } : { left: 0 }),
    width: 215,
    padding: 6,
    zIndex: 70,
    display: "grid",
    gap: 2,
  };

  return (
    <div ref={wrapRef} style={{ position: "relative", display: "inline-flex" }}>
      <input
        ref={imgInputRef}
        type="file"
        accept="image/*"
        multiple
        style={{ display: "none" }}
        onChange={(e) => handlePicked(e, "image")}
      />
      <input
        ref={fileInputRef}
        type="file"
        multiple
        style={{ display: "none" }}
        onChange={(e) => handlePicked(e, "file")}
      />
      <input
        ref={folderInputRef}
        type="file"
        multiple
        style={{ display: "none" }}
        onChange={(e) => handlePicked(e, "folder")}
      />

      <button
        type="button"
        disabled={disabled}
        className={compact ? "btn btn-secondary btn-sm btn-icon" : "composer-pill-btn"}
        onClick={() => setOpen((o) => !o)}
        title="Attach images, files, or folders"
        aria-label="Attach images, files, or folders"
      >
        <Paperclip size={compact ? 15 : 12} />
        {!compact && <span>{label}</span>}
      </button>

      {open && (
        <div className="card-elevated animate-in" style={menuStyle} role="menu" aria-label="Attachment options">
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            style={{ justifyContent: "flex-start", gap: 8, width: "100%" }}
            onClick={() => imgInputRef.current?.click()}
            role="menuitem"
          >
            <ImageIcon size={14} color="var(--accent)" />
            <span>Upload Images</span>
          </button>
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            style={{ justifyContent: "flex-start", gap: 8, width: "100%" }}
            onClick={() => fileInputRef.current?.click()}
            role="menuitem"
          >
            <FileText size={14} color="var(--accent)" />
            <span>Upload Files</span>
          </button>
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            style={{ justifyContent: "flex-start", gap: 8, width: "100%" }}
            onClick={() => folderInputRef.current?.click()}
            role="menuitem"
          >
            <FolderUp size={14} color="var(--accent)" />
            <span>Upload Folder</span>
          </button>
        </div>
      )}
    </div>
  );
}
