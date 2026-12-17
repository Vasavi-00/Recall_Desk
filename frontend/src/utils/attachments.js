const TEXT_EXTENSIONS = new Set([
  "txt", "log", "json", "md", "csv", "py", "js", "jsx", "ts", "tsx",
  "html", "css", "yml", "yaml", "xml", "ini", "cfg", "conf", "sql", "sh",
]);

export function formatBytes(bytes) {
  const b = Number(bytes) || 0;
  if (b < 1024) return `${b} B`;
  if (b < 1024 * 1024) return `${(b / 1024).toFixed(1)} KB`;
  return `${(b / (1024 * 1024)).toFixed(1)} MB`;
}

function isReadableTextFile(file) {
  const type = String(file?.type || "").toLowerCase();
  if (type.startsWith("text/") || type === "application/json" || type === "application/xml") {
    return true;
  }
  const name = String(file?.name || "");
  const ext = name.includes(".") ? name.split(".").pop().toLowerCase() : "";
  return TEXT_EXTENSIONS.has(ext);
}

async function readTextSnippet(file, maxChars = 2200) {
  if (!file || typeof file.text !== "function") return "";
  try {
    const raw = await file.text();
    if (!raw) return "";
    const trimmed = raw.trim();
    return trimmed.length > maxChars ? `${trimmed.slice(0, maxChars)}\n... [truncated]` : trimmed;
  } catch {
    return "";
  }
}

async function readImageDataUrl(file) {
  if (!file || typeof FileReader === "undefined") return "";
  if ((file.size || 0) > 4 * 1024 * 1024) return "";
  return new Promise((resolve) => {
    const reader = new FileReader();
    reader.onload = () => resolve(typeof reader.result === "string" ? reader.result : "");
    reader.onerror = () => resolve("");
    reader.readAsDataURL(file);
  });
}

export async function processAttachmentFiles(fileList, kind = "file") {
  const files = Array.from(fileList || []);
  if (files.length === 0) return [];

  const stamp = Date.now();
  if (kind === "folder") {
    const firstRel = files[0]?.webkitRelativePath || files[0]?.name || "Selected Folder";
    const folderName = firstRel.includes("/") ? firstRel.split("/")[0] : "Attached Folder";
    const totalSize = files.reduce((acc, f) => acc + (Number(f.size) || 0), 0);
    const paths = files.slice(0, 25).map((f) => f.webkitRelativePath || f.name);
    const snippets = [];
    for (const f of files) {
      if (snippets.length >= 2) break;
      if (isReadableTextFile(f) && (f.size || 0) <= 256 * 1024) {
        const snippet = await readTextSnippet(f, 900);
        if (snippet) {
          snippets.push({ path: f.webkitRelativePath || f.name, snippet });
        }
      }
    }
    return [
      {
        id: `att_folder_${stamp}_${Math.random().toString(36).slice(2, 7)}`,
        kind: "folder",
        name: folderName,
        size: totalSize,
        fileCount: files.length,
        paths,
        snippets,
      },
    ];
  }

  const results = [];
  for (let i = 0; i < files.length; i += 1) {
    const f = files[i];
    const isImg = kind === "image" || String(f.type || "").toLowerCase().startsWith("image/");
    if (isImg) {
      const previewUrl = await readImageDataUrl(f);
      results.push({
        id: `att_img_${stamp}_${i}_${Math.random().toString(36).slice(2, 7)}`,
        kind: "image",
        name: f.name || `image-${i + 1}`,
        size: Number(f.size) || 0,
        mimeType: f.type || "image/*",
        previewUrl,
      });
    } else {
      const snippet =
        isReadableTextFile(f) && (f.size || 0) <= 512 * 1024
          ? await readTextSnippet(f, 1800)
          : "";
      results.push({
        id: `att_file_${stamp}_${i}_${Math.random().toString(36).slice(2, 7)}`,
        kind: "file",
        name: f.name || `file-${i + 1}`,
        size: Number(f.size) || 0,
        mimeType: f.type || "application/octet-stream",
        snippet,
      });
    }
  }
  return results;
}

export function formatAttachmentsForPrompt(attachments = []) {
  if (!Array.isArray(attachments) || attachments.length === 0) return "";
  const blocks = [];
  for (const att of attachments) {
    if (att.kind === "image") {
      blocks.push(`[Attached Image: ${att.name} (${att.mimeType || "image"}, ${formatBytes(att.size)})]`);
    } else if (att.kind === "folder") {
      const list = (att.paths || []).slice(0, 12).join(", ");
      const more = (att.fileCount || 0) > 12 ? ` (+${att.fileCount - 12} more files)` : "";
      let entry = `[Attached Folder: ${att.name} | ${att.fileCount} file(s), ${formatBytes(att.size)} total | Files: ${list}${more}]`;
      for (const sn of att.snippets || []) {
        entry += `\n--- ${sn.path} ---\n${sn.snippet}`;
      }
      blocks.push(entry);
    } else {
      let entry = `[Attached File: ${att.name} (${att.mimeType || "file"}, ${formatBytes(att.size)})]`;
      if (att.snippet) {
        entry += `\n${att.snippet}`;
      }
      blocks.push(entry);
    }
  }
  const combined = blocks.join("\n\n");
  return combined.length > 2600 ? `${combined.slice(0, 2600)}\n... [attachment context truncated]` : combined;
}
