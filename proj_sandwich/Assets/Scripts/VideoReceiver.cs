using UnityEngine;
using UnityEngine.UI;
using Unity.WebRTC;
using System;
using System.Collections.Generic;
using System.Net.WebSockets;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

public class VideoReceiver : MonoBehaviour
{
    [Header("Signaling Server")]
    public string serverUrl = "ws://localhost:8000/ws";
    public string unityId = "unity1";
    public string targetCarId = "car1";

    [Header("Video Display")]
    public RawImage videoDisplay;
    public int textureWidth = 1280;
    public int textureHeight = 720;

    private ClientWebSocket ws;
    private RTCPeerConnection peerConnection;
    private Queue<string> messageQueue = new Queue<string>();
    private CancellationTokenSource cancellationTokenSource;
    private VideoStreamTrack receivedVideoTrack;
    private Texture2D videoTexture;

    private bool isReconnecting = false;

    private void Start()
    {
        StartCoroutine(WebRTC.Update());
        videoTexture = new Texture2D(textureWidth, textureHeight, TextureFormat.RGBA32, false);
        videoDisplay.texture = videoTexture;
        SetupPeerConnection();
        cancellationTokenSource = new CancellationTokenSource();
        _ = ConnectWebSocket();
    }

    private async Task ConnectWebSocket()
    {
        ws = new ClientWebSocket();
        try
        {
            await ws.ConnectAsync(new Uri(serverUrl), cancellationTokenSource.Token);
            Debug.Log("[Unity] Connected to signaling server");
            var regMsg = new RegisterMessage { type = "register", id = unityId };
            await SendMessageAsync(JsonUtility.ToJson(regMsg));
            Debug.Log($"[Unity] Registered as '{unityId}'");
            _ = KeepAliveLoop();
            StartCoroutine(SendOffer());
            await ReceiveLoop();
        }
        catch (Exception e)
        {
            Debug.LogError("[Unity] ❌ WebSocket Error: " + e.Message);
        }
    }

    private async Task KeepAliveLoop()
    {
        while (ws.State == WebSocketState.Open)
        {
            await Task.Delay(15000);
            try
            {
                await ws.SendAsync(
                    new ArraySegment<byte>(Encoding.UTF8.GetBytes("ping")),
                    WebSocketMessageType.Text,
                    true,
                    cancellationTokenSource.Token
                );
            }
            catch {}
        }
    }

    private async Task ReceiveLoop()
    {
        var buffer = new byte[4096];
        while (ws.State == WebSocketState.Open)
        {
            var result = await ws.ReceiveAsync(new ArraySegment<byte>(buffer), cancellationTokenSource.Token);
            if (result.MessageType == WebSocketMessageType.Text)
            {
                string msg = Encoding.UTF8.GetString(buffer, 0, result.Count);
                if (!string.IsNullOrWhiteSpace(msg) && msg.Contains("type"))
                {
                    lock (messageQueue)
                    {
                        messageQueue.Enqueue(msg);
                    }
                }
            }
        }
    }

    private async Task SendMessageAsync(string message)
    {
        if (ws.State == WebSocketState.Open)
        {
            var bytes = Encoding.UTF8.GetBytes(message);
            await ws.SendAsync(new ArraySegment<byte>(bytes), WebSocketMessageType.Text, true, cancellationTokenSource.Token);
        }
    }

    private void OnDestroy()
    {
        cancellationTokenSource?.Cancel();
        ws?.Dispose();
        peerConnection?.Close();
        peerConnection?.Dispose();
        receivedVideoTrack?.Dispose();
    }

    private void SetupPeerConnection()
    {
        RTCConfiguration config = default;
        config.iceServers = new RTCIceServer[]
        {
            new RTCIceServer { urls = new[] { "stun:stun.l.google.com:19302" } },
            new RTCIceServer
            {
                urls = new[] { "turn:global.relay.metered.ca:80" }, 
                username = "your_username",
                credential = "your_credential"
            }
        };

        peerConnection = new RTCPeerConnection(ref config);
        peerConnection.AddTransceiver(TrackKind.Video);

        peerConnection.OnIceCandidate = candidate =>
        {
            if (!string.IsNullOrEmpty(candidate.Candidate))
            {
                var candMsg = new CandidateMessage
                {
                    type = "candidate",
                    from = unityId,
                    to = targetCarId,
                    candidate = candidate.Candidate,
                    sdpMid = candidate.SdpMid,
                    sdpMLineIndex = candidate.SdpMLineIndex
                };
                _ = SendMessageAsync(JsonUtility.ToJson(candMsg));
            }
        };

        peerConnection.OnIceConnectionChange = state =>
        {
            Debug.Log("[Unity] ICE connection state: " + state);
            if ((state == RTCIceConnectionState.Disconnected || state == RTCIceConnectionState.Failed || state == RTCIceConnectionState.Closed) && !isReconnecting)
            {
                isReconnecting = true;
                Debug.Log("[Unity] ICE failed/disconnected, trying to reconnect...");
                Invoke("RestartConnection", 2.5f);
            }
        };

        peerConnection.OnTrack = e =>
        {
            if (e.Track is VideoStreamTrack videoTrack)
            {
                Debug.Log("[Unity] 📺 Received video track");
                receivedVideoTrack = videoTrack;
                receivedVideoTrack.OnVideoReceived += OnVideoReceived;
            }
        };
    }

    private void RestartConnection()
    {
        peerConnection?.Close();
        peerConnection?.Dispose();
        peerConnection = null;
        receivedVideoTrack?.Dispose();
        receivedVideoTrack = null;
        SetupPeerConnection();
        StartCoroutine(SendOffer());
        isReconnecting = false;
    }

    private void OnVideoReceived(Texture texture)
    {
        videoDisplay.texture = texture;
    }

    private void Update()
    {
        while (messageQueue.Count > 0)
        {
            string msg;
            lock (messageQueue)
            {
                msg = messageQueue.Dequeue();
            }
            HandleSignalingMessage(msg);
        }
    }

    private void HandleSignalingMessage(string message)
    {
        var data = JsonUtility.FromJson<MessageTypeOnly>(message);
        switch (data.type)
        {
            case "answer":
                var answerData = JsonUtility.FromJson<SdpMessage>(message);
                var answerDesc = new RTCSessionDescription { type = RTCSdpType.Answer, sdp = answerData.sdp };
                var opRemoteDesc = peerConnection.SetRemoteDescription(ref answerDesc);
                if (opRemoteDesc.IsError)
                    Debug.LogError("[Unity] Failed to set remote SDP: " + opRemoteDesc.Error.message);
                else
                    Debug.Log("[Unity] Answer received and set");
                break;

            case "candidate":
                var candData = JsonUtility.FromJson<CandidateMessage>(message);
                var candidateInit = new RTCIceCandidateInit
                {
                    candidate = candData.candidate,
                    sdpMid = candData.sdpMid,
                    sdpMLineIndex = candData.sdpMLineIndex.HasValue ? candData.sdpMLineIndex.Value : 0
                };
                peerConnection.AddIceCandidate(new RTCIceCandidate(candidateInit));
                Debug.Log("[Unity] ➕ ICE candidate added");
                break;
        }
    }

    private System.Collections.IEnumerator SendOffer()
    {
        var offerOp = peerConnection.CreateOffer();
        yield return offerOp;

        if (offerOp.IsError)
        {
            Debug.LogError("[Unity] Offer creation failed: " + offerOp.Error.message);
            yield break;
        }

        var desc = offerOp.Desc;
        var localDescOp = peerConnection.SetLocalDescription(ref desc);
        yield return localDescOp;

        if (localDescOp.IsError)
        {
            Debug.LogError("[Unity] Failed to set local description: " + localDescOp.Error.message);
            yield break;
        }

        var offerMessage = new SdpMessage
        {
            type = "offer",
            from = unityId,
            to = targetCarId,
            sdp = peerConnection.LocalDescription.sdp
        };
        _ = SendMessageAsync(JsonUtility.ToJson(offerMessage));
        Debug.Log("[Unity] Sent offer to " + targetCarId);
    }

    [Serializable]
    public class MessageTypeOnly { public string type; }

    [Serializable]
    public class RegisterMessage { public string type; public string id; }

    [Serializable]
    public class SdpMessage { public string type; public string from; public string to; public string sdp; }

    [Serializable]
    public class CandidateMessage
    {
        public string type;
        public string from;
        public string to;
        public string candidate;
        public string sdpMid;
        public int? sdpMLineIndex;
    }
}
