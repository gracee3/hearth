"use strict";
const byId = id => document.getElementById(id);
let selected = null;
let pending = false;
let refreshing = false;
let lastServiceMessage = "";

function message(text, error = false) {
  byId("message").textContent = text;
  byId("message").classList.toggle("error", error);
}

async function api(path, body) {
  const options = {cache: "no-store", credentials: "same-origin"};
  if (body !== undefined) {
    options.method = "POST";
    options.headers = {"Content-Type": "application/json", "X-Hearth-Request": "1"};
    options.body = JSON.stringify(body);
  }
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Request failed.");
  return data;
}

function updatePassword() {
  const secured = byId("security").value !== "open";
  byId("password-field").hidden = !secured;
  byId("password").required = secured;
}

async function refresh() {
  if (refreshing) return;
  refreshing = true;
  try {
    const data = await api("/api/status");
    const connected = data.state === "COMPLETED";
    byId("state").textContent = !data.adapter_present ? "Alfa not detected" : data.connecting ? "Connecting…" : connected ? "Wi-Fi connected" : "Not connected";
    byId("connection").textContent = connected ? `${data.ssid} · see provider status below` : data.adapter_present ? "Ready to choose an upstream network" : "Check the Alfa USB connection";
    byId("address").textContent = data.addresses.length ? `IPv4: ${data.addresses.join(", ")}` : "";
    byId("disconnect").disabled = !connected || data.connecting;
    byId("scan").disabled = !data.adapter_present || data.connecting || pending;
    byId("connect").disabled = !data.adapter_present || data.connecting || pending;
    byId("security").querySelector('[value="wpa3"]').disabled = !data.wpa3_supported;
    if (data.message && !pending && data.message !== lastServiceMessage) {
      lastServiceMessage = data.message;
      message(data.message, data.message.startsWith("Connection did not") || data.message.startsWith("Wi-Fi control was lost"));
    }
  } catch (error) {
    byId("state").textContent = "Status unavailable";
    message(error.message, true);
  } finally { refreshing = false; }
}

byId("scan").addEventListener("click", async () => {
  pending = true;
  byId("scan").disabled = true;
  byId("connect").disabled = true;
  message("Scanning nearby networks…");
  try {
    const data = await api("/api/wifi/scan", {});
    const list = byId("networks");
    list.replaceChildren();
    for (const network of data.networks) {
      const row = document.createElement("li");
      const button = document.createElement("button");
      button.type = "button";
      button.className = "network-choice";
      button.disabled = network.modes.length === 0;
      const name = document.createElement("strong");
      name.textContent = network.ssid;
      const details = document.createElement("span");
      const security = network.modes.map(mode => ({wpa2: "WPA2", wpa3: "WPA3", open: "Open"})[mode]).join(" / ") || "Unsupported security";
      details.textContent = `${security} · ${network.signal} dBm · ${network.frequency >= 5925 ? "6" : network.frequency >= 4900 ? "5" : "2.4"} GHz`;
      button.append(name, details);
      button.addEventListener("click", () => {
        selected = network;
        byId("ssid").value = network.ssid;
        const wpa3Available = !byId("security").querySelector('[value="wpa3"]').disabled;
        byId("security").value = network.modes.includes("wpa3") && wpa3Available ? "wpa3" : network.modes.includes("wpa2") ? "wpa2" : network.modes.includes("open") ? "open" : "wpa3";
        byId("password").value = "";
        updatePassword();
        byId("connect-form").scrollIntoView({behavior: "smooth", block: "center"});
        if (byId("security").value !== "open") byId("password").focus();
        message(`Selected ${network.ssid}.`);
      });
      row.append(button);
      list.append(row);
    }
    if (!data.networks.length) {
      const empty = document.createElement("li");
      empty.className = "empty";
      empty.textContent = "No named networks found. Try again, or enter a hidden SSID below.";
      list.append(empty);
    }
    message(`Found ${data.networks.length} networks.`);
  } catch (error) { message(error.message, true); }
  finally { pending = false; await refresh(); }
});

byId("ssid").addEventListener("input", () => { selected = null; });
byId("security").addEventListener("change", updatePassword);
byId("show-password").addEventListener("click", () => {
  const visible = byId("password").type === "password";
  byId("password").type = visible ? "text" : "password";
  byId("show-password").textContent = visible ? "Hide" : "Show";
  byId("show-password").setAttribute("aria-pressed", String(visible));
});
byId("connect-form").addEventListener("submit", async event => {
  event.preventDefault();
  if (pending) return;
  const bytes = new TextEncoder().encode(byId("ssid").value);
  const hex = selected ? selected.ssid_hex : Array.from(bytes, byte => byte.toString(16).padStart(2, "0")).join("");
  pending = true;
  byId("connect").disabled = true;
  try {
    await api("/api/wifi/connect", {ssid_hex: hex, mode: byId("security").value, password: byId("password").value});
    byId("password").value = "";
    message("Connecting through the Alfa…");
  } catch (error) { message(error.message, true); }
  finally { pending = false; await refresh(); }
});
byId("disconnect").addEventListener("click", async () => {
  try { await api("/api/wifi/disconnect", {}); await refresh(); }
  catch (error) { message(error.message, true); }
});
updatePassword();
refresh();
setInterval(refresh, 5000);

let portalView = null;
let portalRefreshing = false;
let portalPosting = false;
async function refreshPortal() {
  if (portalRefreshing) return;
  portalRefreshing = true;
  try {
    const data = await api('/api/portal/status');
    portalView = data;
    const labels = {waiting_network:'Waiting for Alfa Wi-Fi and DHCP', checking:'Checking this uplink…', authenticating:'Applying approved acceptance…',
      online:'Internet verified through Alfa', awaiting_approval:'Review provider terms to continue', approval_changed:'Portal changed — renewed approval required',
      authentication_failed:'Acceptance did not establish verified internet access', submission_failed:'The provider did not accept the proposed action',
      cancelled:'Portal activity cancelled', dns_failed:'Uplink DNS failed', offline:'Uplink is offline', degraded:'Internet access could not be verified',
      uncertain:'Portal needs manual review', error:'Portal check failed'};
    byId('portal-state').textContent = labels[data.state] || 'Portal state unavailable';
    byId('portal-verification').textContent = data.connectivity?.verified ? 'Two independent HTTPS checks passed with certificate validation.' : (data.reason || 'Internet access is not verified.');
    const plan = data.plan;
    byId('portal-review').hidden = !plan;
    if (plan) {
      byId('portal-provider').textContent = plan.title || plan.provider;
      byId('portal-origin').textContent = `Portal: ${plan.portal_origin || 'unknown'}${data.remembered ? ' · matching saved approval' : ''}`;
      byId('portal-transport').textContent = plan.transport;
      byId('portal-terms').textContent = plan.terms;
      byId('portal-page-text').textContent = plan.page_text;
      byId('portal-actions').replaceChildren();
      for (const action of plan.actions || []) {
        const li = document.createElement('li');
        li.textContent = action.check ? 'Check the acceptance checkbox.' : 'Click Continue, then verify HTTPS internet access independently.';
        byId('portal-actions').append(li);
      }
      byId('portal-reasons').textContent = (plan.reasons || []).join('. ');
    }
    const canApprove = !!(plan?.recognized && data.review_id && !data.busy && !portalPosting && ['awaiting_approval','approval_changed','authentication_failed','submission_failed'].includes(data.state));
    byId('portal-once').disabled = !canApprove;
    byId('portal-remember').disabled = !canApprove;
    byId('portal-retry').disabled = data.busy || portalPosting || data.state === 'waiting_network';
    byId('portal-cancel').disabled = portalPosting || data.state === 'waiting_network';
  } catch (error) {
    portalView = null;
    byId('portal-state').textContent = 'Portal service unavailable. Wi-Fi controls remain available.';
    byId('portal-once').disabled = true;
    byId('portal-remember').disabled = true;
  } finally { portalRefreshing = false; }
}
for (const [id, action] of [['portal-once','approve-once'],['portal-remember','approve-remember'],['portal-retry','retry'],['portal-cancel','cancel']]) {
  byId(id).addEventListener('click', async () => {
    if (portalPosting) return;
    const view = portalView;
    portalPosting = true;
    byId('portal-once').disabled = true;
    byId('portal-remember').disabled = true;
    try {
      await api('/api/portal/' + action, action.startsWith('approve') ? {review_id:view?.review_id, fingerprint:view?.plan?.fingerprint} : {});
      byId('portal-message').textContent = action === 'approve-remember' ? 'Approval saved for matching portals on this network.' : action.startsWith('approve') ? 'One attempt approved.' : 'Request accepted.';
    } catch (error) { byId('portal-message').textContent = error.message; }
    finally { portalPosting = false; await refreshPortal(); }
  });
}
refreshPortal();
setInterval(refreshPortal, 3000);


async function refreshNetwork() {
  const summary = document.getElementById("network-summary");
  try {
    const data = await api("/api/network/status");
    const labels = {
      "wan-sat": "Starlink", "wan-cell": "Cellular",
      "wan-wifi": "Alfa Wi-Fi", "wan-phone": "Android tether",
    };
    const selection = byId("selection-summary");
    const preview = data.selection_preview;
    selection.hidden = !preview;
    if (preview) {
      selection.textContent = "Routing preview · " + preview.mode + " · " +
        (labels[preview.selected] || "no eligible WAN");
      if (labels[preview.pending]) selection.textContent += " · considering " + labels[preview.pending];
    }
    const age = Date.now() / 1000 - data.sampled_at;
    if (!Number.isFinite(data.sampled_at) || age < -5 || age > 90) {
      summary.textContent = "Telemetry unavailable or stale";
      return;
    }
    const health = Object.entries(labels).map(([name, label]) =>
      label + " " + (data.wans[name] || "unknown")
    );
    if (labels[data.active]) health.push("Preferred by probes " + labels[data.active]);
    if (Number.isFinite(data.temperature_celsius)) {
      health.push(data.temperature_celsius.toFixed(1) + " °C");
    }
    if (data.energy_mode) health.push("Energy mode " + data.energy_mode);
    if (data.energy_advisory && data.energy_advisory !== data.energy_mode) {
      health.push("Suggested " + data.energy_advisory);
    }
    summary.textContent = health.join(" · ");
  } catch {
    byId("selection-summary").hidden = true;
    summary.textContent = "Telemetry unavailable";
  }
}

refreshNetwork();
setInterval(refreshNetwork, 15000);
let manualRefreshing = false;
let manualPosting = false;
async function refreshManual() {
  if (manualRefreshing) return;
  manualRefreshing = true;
  try {
    const view = await api('/api/portal/manual');
    byId('proxy-status').textContent = view.reason || view.state;
    byId('proxy-expiry').textContent = view.active ? `Expires ${new Date(view.expires_at).toLocaleTimeString()} · ${view.remaining_seconds} seconds remaining` : '';
    byId('proxy-instructions').hidden = !view.active;
    byId('proxy-command').textContent = view.ssh_forward || '';
    byId('proxy-start').disabled = manualPosting || ['starting','active','stopping'].includes(view.state);
    byId('proxy-stop').disabled = manualPosting || !['starting','active'].includes(view.state);
    byId('proxy-verify').disabled = manualPosting || !view.active || view.verifying;
    byId('proxy-connectivity').textContent = view.verifying ? 'Verifying HTTPS through the manual namespace…' : view.connectivity ? (view.connectivity.verified ? 'Two independent HTTPS checks passed through this manual session.' : 'HTTPS connectivity is not verified.') : 'No verification has run for this manual session.';
  } catch (error) { byId('proxy-status').textContent = error.message; }
  finally { manualRefreshing = false; }
}
for (const [id, action] of [['proxy-start','start'],['proxy-stop','stop'],['proxy-verify','verify']]) {
  byId(id).addEventListener('click', async () => {
    if (manualPosting) return;
    manualPosting = true;
    try {
      await api('/api/portal/manual/' + action, action === 'start' ? {seconds:Number(byId('proxy-duration').value)} : {});
      byId('proxy-message').textContent = 'Request accepted.';
    } catch (error) { byId('proxy-message').textContent = error.message; }
    finally { manualPosting = false; await refreshManual(); }
  });
}
async function refreshApprovals() {
  try {
    const {approvals} = await api('/api/portal/approvals');
    byId('approvals-list').replaceChildren();
    if (!approvals.length) {
      const empty = document.createElement('li'); empty.textContent = 'No remembered approvals.'; byId('approvals-list').append(empty);
    }
    for (const approval of approvals) {
      const row = document.createElement('li');
      const name = document.createElement('p');
      const bytes = Uint8Array.from((approval.ssid_hex || '').match(/.{2}/g) || [], x => parseInt(x,16));
      name.textContent = `${new TextDecoder().decode(bytes)} · ${approval.portal_origin} · ${approval.auto_authenticate ? 'enabled' : 'disabled'}`;
      row.append(name);
      for (const [label, action] of [['View','view'],['Disable','disable'],['Forget','forget']]) {
        const button = document.createElement('button'); button.className = 'quiet'; button.type = 'button'; button.textContent = label;
        button.disabled = action === 'disable' && !approval.auto_authenticate;
        button.addEventListener('click', async () => {
          button.disabled = true;
          try {
            const result = await api('/api/portal/approvals/'+action,{profile_id:approval.network_key});
            if (action === 'view') {
              byId('approval-details').hidden = false;
              byId('approval-title').textContent = result.portal_origin;
              byId('approval-terms').textContent = result.terms;
              byId('approval-actions').textContent = `Approved ${result.approved_utc} · ${result.auto_authenticate ? 'automatic matching acceptance enabled' : 'disabled'}`;
            } else {
              byId('approval-details').hidden = true;
              byId('approvals-message').textContent = action === 'forget' ? 'Approval and authentication profile forgotten.' : 'Remembered automatic acceptance disabled.';
              await refreshApprovals(); await refreshPortal();
            }
          } catch (error) { byId('approvals-message').textContent = error.message; }
          finally { button.disabled = false; }
        });
        row.append(button);
      }
      byId('approvals-list').append(row);
    }
  } catch (error) { byId('approvals-message').textContent = error.message; }
}
byId('approvals-refresh').addEventListener('click',refreshApprovals);
refreshManual(); refreshApprovals();
setInterval(refreshManual,2000);


function settingsList(id, labels) {
  const items = labels.map(label => {
    const item = document.createElement("li");
    item.textContent = label;
    return item;
  });
  byId(id).replaceChildren(...items);
}

async function refreshSettings() {
  const button = byId("settings-refresh");
  const status = byId("settings-status");
  button.disabled = true;
  status.textContent = "Loading settings…";
  try {
    const data = await api("/api/settings");
    byId("settings-management").textContent =
      "Dashboard addresses: " + data.management.hosts.join(", ");
    settingsList("settings-interfaces", data.interfaces.map(row =>
      row.role + " (" + row.name + ") · " + (row.present ? "present" : "absent")
    ));
    const {profiles} = await api("/api/wifi/profiles");
    settingsList("settings-profiles", profiles.map(profile => {
      const state = profile.current ? "connected" : profile.disabled ? "disabled" :
        profile.temporarily_disabled ? "temporarily disabled" : "available";
      return (profile.ssid || "Hidden network") + " · " + state;
    }));
    status.textContent = profiles.length ? "" : "No saved Alfa connections.";
  } catch (error) {
    settingsList("settings-profiles", []);
    status.textContent = error.message;
  } finally {
    button.disabled = false;
  }
}

byId("settings-refresh").addEventListener("click", refreshSettings);
refreshSettings();
