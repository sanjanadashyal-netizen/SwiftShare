
const API_BASE = "/api";
const MAX_FILE_SIZE = 2 * 1024 * 1024 * 1024;
const ALLOWED_FILE_EXTENSIONS = new Set([
    ".png", ".jpg", ".jpeg", ".gif", ".webp",
    ".pdf", ".txt", ".docx", ".xlsx", ".pptx",
    ".mp3", ".wav", ".mp4", ".webm",
    ".zip", ".7z", ".tar", ".gz"
]);

const fileInput = document.getElementById("fileInput");
const browseBtn = document.getElementById("browseBtn");
const dropZone = document.getElementById("dropZone");
const sendBtn = document.getElementById("sendBtn");
const selectedFile = document.getElementById("selectedFile");

const sendResult = document.getElementById("sendResult");
const shareCode = document.getElementById("shareCode");
const sendStatus = document.getElementById("sendStatus");

const codeInput = document.getElementById("codeInput");
const receiveBtn = document.getElementById("receiveBtn");
const receiveResult = document.getElementById("receiveResult");
const receivedFilename = document.getElementById("receivedFilename");
const receivedFilesize = document.getElementById("receivedFilesize");
const downloadBtn = document.getElementById("downloadBtn");

const toast = document.getElementById("toast");

let selectedFileObject = null;
let activeTransferCode = null;
let toastTimer;

function showToast(message) {
    toast.textContent = message;
    toast.classList.add("show");

    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
        toast.classList.remove("show");
    }, 3000);
}

function formatFileSize(bytes) {
    if (bytes < 1024) return `${bytes} Bytes`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function rejectSelectedFile(message) {
    selectedFileObject = null;
    selectedFile.textContent =
        "Maximum file size: 2 GB. Allowed: images, documents, audio/video, archives.";
    sendBtn.disabled = true;
    sendResult.classList.add("hidden");
    fileInput.value = "";
    showToast(message);
}

function selectFile(file) {
    if (!file) return;

    if (file.size === 0) {
        rejectSelectedFile("Empty files cannot be uploaded.");
        return;
    }

    if (file.size > MAX_FILE_SIZE) {
        rejectSelectedFile("Maximum allowed file size is 2 GB.");
        return;
    }

    const extension = file.name.slice(file.name.lastIndexOf(".")).toLowerCase();
    if (!ALLOWED_FILE_EXTENSIONS.has(extension)) {
        rejectSelectedFile("This file type is not allowed.");
        return;
    }

    selectedFileObject = file;
    selectedFile.textContent =
        `${file.name} • ${formatFileSize(file.size)}`;

    sendBtn.disabled = false;
    sendResult.classList.add("hidden");
}

browseBtn.addEventListener("click", () => {
    fileInput.click();
});

dropZone.addEventListener("click", (event) => {
    if (
        event.target !== browseBtn &&
        event.target !== fileInput
    ) {
        fileInput.click();
    }
});

fileInput.addEventListener("change", () => {
    selectFile(fileInput.files[0]);
});

["dragenter", "dragover"].forEach(eventName => {
    dropZone.addEventListener(eventName, event => {
        event.preventDefault();
        dropZone.classList.add("drag-over");
    });
});

["dragleave", "drop"].forEach(eventName => {
    dropZone.addEventListener(eventName, event => {
        event.preventDefault();
        dropZone.classList.remove("drag-over");
    });
});

dropZone.addEventListener("drop", event => {
    const file = event.dataTransfer.files[0];
    selectFile(file);
});

async function createTransfer() {
    const response = await fetch(`${API_BASE}/transfers/create`, {
        method: "POST"
    });

    const data = await response.json();

    if (!response.ok) {
        throw new Error(data.detail || "Could not create sharing code.");
    }

    return data.code;
}

async function uploadFile(code, file) {
    const formData = new FormData();
    formData.append("file", file);

    const response = await fetch(
        `${API_BASE}/transfers/upload`,
        {
            method: "POST",
            headers: { "X-Transfer-Token": code },
            body: formData
        }
    );

    const data = response.headers.get("content-type")?.includes("application/json")
        ? await response.json()
        : {};

    if (!response.ok) {
        throw new Error(
            data.detail || (
                response.status === 413
                    ? "The upload exceeds the server's request-size limit."
                    : `Upload failed (${response.status}).`
            )
        );
    }

    return data;
}

sendBtn.addEventListener("click", async () => {
    if (!selectedFileObject) {
        showToast("Please select a file first.");
        return;
    }

    sendBtn.disabled = true;
    sendBtn.textContent = "Creating sharing code...";
    sendResult.classList.add("hidden");

    try {
        const code = await createTransfer();

        sendBtn.textContent = "Uploading file...";

        const result = await uploadFile(code, selectedFileObject);

        activeTransferCode = code;
        shareCode.textContent = code;

        // Generate QR code for receiving the file
        const qrContainer = document.getElementById("qrCode");
        qrContainer.innerHTML = "";

        const receiveUrl = `${window.location.origin}/#token=${code}`;

        new QRCode(qrContainer, {
            text: receiveUrl,
            width: 150,
            height: 150,
            colorDark: "#111827",
            colorLight: "#ffffff",
            correctLevel: QRCode.CorrectLevel.H
        });

        sendStatus.textContent = "✓ File uploaded successfully!";
        sendResult.classList.remove("hidden");

        showToast("Your file is ready to share!");

    } catch (error) {
        showToast(error.message);
        sendBtn.disabled = false;
    } finally {
        sendBtn.textContent = "Generate Code & Upload";

        if (selectedFileObject && !activeTransferCode) {
            sendBtn.disabled = false;
        }
    }
});

codeInput.addEventListener("input", () => {
    codeInput.value = codeInput.value
        .replace(/[^a-f0-9]/gi, "")
        .slice(0, 32)
        .toLowerCase();
    receiveResult.classList.add("hidden");
});

receiveBtn.addEventListener("click", async () => {
    const code = codeInput.value.trim();

    if (!/^[a-f0-9]{32}$/.test(code)) {
        showToast("Enter a valid 32-character sharing token.");
        return;
    }

    receiveBtn.disabled = true;
    receiveBtn.textContent = "Searching...";
    receiveResult.classList.add("hidden");

    try {
        const response = await fetch(
            `${API_BASE}/transfers/lookup`,
            { headers: { "X-Transfer-Token": code } }
        );

        const data = await response.json();

        if (!response.ok) {
            throw new Error(data.detail || "Transfer not found.");
        }

        if (data.status !== "ready") {
            throw new Error("The file is not ready yet.");
        }

        activeTransferCode = code;
        receivedFilename.textContent = data.filename || "Shared file";
        receivedFilesize.textContent = formatFileSize(data.file_size || 0);

        receiveResult.classList.remove("hidden");
        showToast("File found successfully!");

    } catch (error) {
        showToast(error.message);
    } finally {
        receiveBtn.disabled = false;
        receiveBtn.textContent = "Find File";
    }
});

downloadBtn.addEventListener("click", async () => {
    const code = codeInput.value.trim();

    if (!/^[a-f0-9]{32}$/.test(code)) {
        showToast("Please enter the sharing token again.");
        return;
    }

    downloadBtn.disabled = true;
    downloadBtn.textContent = "Downloading...";

    try {
        const response = await fetch(
            `${API_BASE}/transfers/download`,
            { headers: { "X-Transfer-Token": code } }
        );

        if (!response.ok) {
            let message = "Download failed.";

            try {
                const data = await response.json();
                message = data.detail || message;
            } catch {}

            throw new Error(message);
        }

        const blob = await response.blob();
        const url = URL.createObjectURL(blob);

        const link = document.createElement("a");
        link.href = url;
        link.download = receivedFilename.textContent;

        document.body.appendChild(link);
        link.click();
        link.remove();

        URL.revokeObjectURL(url);

        showToast("Download completed!");

    } catch (error) {
        showToast(error.message);
    } finally {
        downloadBtn.disabled = false;
        downloadBtn.textContent = "↓ Download File";
    }
});

// Copy sharing code
document.getElementById("copyCodeBtn").addEventListener("click", async () => {
    try {
        await navigator.clipboard.writeText(shareCode.textContent);
        showToast("Sharing code copied!");
    } catch {
        showToast("Could not copy code. Please copy it manually.");
    }
});

const receiveToken = new URLSearchParams(window.location.hash.slice(1))
    .get("token");

if (receiveToken) {
    codeInput.value = receiveToken;
    window.history.replaceState(
        null,
        "",
        window.location.pathname + window.location.search
    );
    receiveBtn.click();
}
