document.getElementById("processBtn").addEventListener("click", async () => {
  const fileInput = document.getElementById("csvFile");
  const statusDiv = document.getElementById("status");

  if (!fileInput.files.length) {
    alert("Please select a CSV file first!");
    return;
  }

  const file = fileInput.files[0];
  const text = await file.text();
  const lines = text.split(/\r?\n/).map(l => l.trim()).filter(l => l.length > 0);

  if (lines.length === 0) {
    alert("The CSV file is empty.");
    return;
  }

  statusDiv.innerText = `Found ${lines.length} rows. Starting enrichment...`;

  chrome.tabs.query({ active: true, currentWindow: true }, async (tabs) => {
    const activeTab = tabs[0];
    if (!activeTab || !activeTab.url.includes("pos.insurancedekho.com")) {
      alert("Please open the POS Insurancedekho lead management page first!");
      return;
    }

    chrome.tabs.sendMessage(activeTab.id, { action: "process_leads", leads: lines }, (response) => {
      if (chrome.runtime.lastError) {
        statusDiv.innerText = "Error: " + chrome.runtime.lastError.message;
      } else {
        statusDiv.innerText = "Enrichment completed successfully!";
      }
    });
  });
});
