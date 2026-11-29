// WebRTC mesh：聲音點對點傳輸，Socket.IO 只轉送訊號。
(() => {
  let stream = null, joined = false, muted = false, ptt = false, held = false, epoch = 0;
  const peers = new Map();
  const voice = window.voice = { roomId: null, join, leave };

  function updateMic() {
    stream?.getAudioTracks().forEach(t => (t.enabled = !muted && (!ptt || held)));
    $('muteBtn').textContent = muted ? '取消靜音' : '靜音';
    $('pttBtn').textContent = '按住說話：' + (ptt ? '開' : '關');
  }
  function removePeer(id) {
    const peer = peers.get(id);
    if (!peer) return;
    peers.delete(id); peer.pc.close(); peer.audio.remove();
  }
  const send = (target, signal) => socket.emit('voice_signal', { target, signal });
  function makePeer(id) {
    if (peers.has(id)) return peers.get(id);
    const pc = new RTCPeerConnection({ iceServers: [{ urls: 'stun:stun.l.google.com:19302' }] });
    const audio = document.body.appendChild(el('audio', { autoplay: true, volume: Number($('volume').value) }));
    const peer = { pc, audio, queue: [], chain: Promise.resolve() };
    peers.set(id, peer);
    stream.getTracks().forEach(t => pc.addTrack(t, stream));
    pc.ontrack = e => { audio.srcObject = e.streams[0] || new MediaStream([e.track]); audio.play().catch(() => report(Error('請點一下頁面以播放語音'))); };
    pc.onicecandidate = e => { if (e.candidate && joined) send(id, { candidate: e.candidate.toJSON() }); };
    pc.onconnectionstatechange = () => { if (['failed', 'closed'].includes(pc.connectionState)) removePeer(id); };
    return peer;
  }

  async function leave(notify = true) {
    ++epoch;
    const was = joined;
    joined = false; held = false; voice.roomId = null;
    [...peers.keys()].forEach(removePeer);
    stream?.getTracks().forEach(t => t.stop());
    stream = null;
    $('voicePanel').hidden = true;
    if (state.info) renderSidebar();
    if (notify && was && socket.connected) await call('voice_leave').catch(console.warn);
  }

  async function join(room) {
    if (voice.roomId === room.id) return;
    await leave();
    const mine = ++epoch;
    voice.roomId = room.id;
    try {
      if (!navigator.mediaDevices?.getUserMedia) throw Error('語音需要使用 localhost 或 HTTPS');
      const media = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (mine !== epoch) return media.getTracks().forEach(t => t.stop());
      stream = media; joined = true; updateMic();
      const r = await call('voice_join', { id: room.id });
      if (mine !== epoch) return;
      $('voiceName').textContent = `${state.info.server.name} / ${room.name}`;
      $('voicePanel').hidden = false;
      renderSidebar();
      for (const { sid } of r.peers) {
        if (mine !== epoch) break;
        const { pc } = makePeer(sid);
        await pc.setLocalDescription(await pc.createOffer());
        send(sid, { description: pc.localDescription.toJSON() });
      }
    } catch (e) {
      if (mine === epoch) { await leave(); report(e); }
    }
  }

  socket.on('voice_signal', ({ sid, signal }) => {
    if (!joined || !stream) return;
    const peer = makePeer(sid), { pc } = peer;
    peer.chain = peer.chain.then(async () => {
      if (!peers.has(sid)) return;
      if (signal.description) {
        await pc.setRemoteDescription(signal.description);
        for (const c of peer.queue.splice(0)) await pc.addIceCandidate(c);
        if (signal.description.type === 'offer') {
          await pc.setLocalDescription(await pc.createAnswer());
          send(sid, { description: pc.localDescription.toJSON() });
        }
      } else if (signal.candidate) {
        if (pc.remoteDescription) await pc.addIceCandidate(signal.candidate);
        else peer.queue.push(signal.candidate);
      }
    }).catch(e => { console.warn(e); removePeer(sid); });
  });
  socket.on('voice_left', d => removePeer(d.sid));
  socket.on('voice_kicked', () => leave(false));
  socket.on('disconnect', () => leave(false));

  $('voiceLeave').onclick = () => leave();
  $('muteBtn').onclick = () => { muted = !muted; updateMic(); };
  $('pttBtn').onclick = () => { ptt = !ptt; held = false; updateMic(); };
  $('volume').oninput = () => peers.forEach(p => (p.audio.volume = Number($('volume').value)));
  addEventListener('keydown', e => {
    if (joined && ptt && e.code === 'Space' && !['INPUT', 'TEXTAREA', 'SELECT', 'BUTTON'].includes(e.target.tagName)) {
      e.preventDefault(); held = true; updateMic();
    }
  });
  addEventListener('keyup', e => { if (e.code === 'Space') { held = false; updateMic(); } });
  addEventListener('blur', () => { held = false; updateMic(); });
})();
