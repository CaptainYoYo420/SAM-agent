chrome.runtime.onMessage.addListener((request, sender, sendResponse) => {
  if (request.action === "process_leads") {
    processLeads(request.leads);
    sendResponse({ status: "started" });
  }
  return true;
});

async function sleep(ms) {
  return new Promise(resolve => setTimeout(resolve, ms));
}

async function processLeads(leads) {
  console.log("Starting lead enrichment for:", leads);
  const results = [["LeadNumber", "Details", "Status", "ResponseData"]];

  for (let i = 0; i < leads.length; i++) {
    const lead = leads[i];
    console.log(`Processing lead ${i+1}/${leads.length}: ${lead}`);

    // Find search input on POS page
    const searchInput = document.querySelector("input[placeholder*=Search], input[type=search], input[type=text]");
    if (searchInput) {
      searchInput.value = lead;
      searchInput.dispatchEvent(new Event(input, { bubbles: true }));
      searchInput.dispatchEvent(new Event(change, { bubbles: true }));

      // Press enter or click search button if any
      searchInput.dispatchEvent(new KeyboardEvent(keydown, { key: Enter, code: Enter, keyCode: 13, bubbles: true }));
    }

    await sleep(2000);

    // Capture any recent api fetch responses or table data
    const tableRows = Array.from(document.querySelectorAll("table tr")).map(tr => tr.innerText).join(" | ");

    results.push([lead, tableRows || "No table data found", "Processed", ""]);
    await sleep(1000);
  }

  // Convert results to CSV and trigger download
  let csvContent = "data:text/csv;charset=utf-8," + results.map(e => e.join(",")).join("\n");
  const encodedUri = encodeURI(csvContent);
  const link = document.createElement("a");
  link.setAttribute("href", encodedUri);
  link.setAttribute("download", "enriched_leads_output.csv");
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
}
