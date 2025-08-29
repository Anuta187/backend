import asyncio
import json
import cv2
import time
from av import VideoFrame
from aiortc import (
    RTCPeerConnection, RTCSessionDescription, VideoStreamTrack,
    RTCConfiguration, RTCIceServer
)
from aiortc.contrib.media import MediaStreamError
from aiortc.sdp import candidate_from_sdp
from fractions import Fraction
import websockets
import threading
import queue

CAR_ID = "car1"
SIGNALING_URL = "ws://192.168.1.166:8000/ws"

class CameraVideoTrack(VideoStreamTrack):
    def __init__(self):
        super().__init__()
        print("[car] >>> Создание нового CameraVideoTrack")
        # Попробуй с другим backend если что-то не так: cv2.CAP_AVFOUNDATION
        self.cap = cv2.VideoCapture(0)
        # self.cap = cv2.VideoCapture(0, cv2.CAP_AVFOUNDATION)  # Раскомментируй если обычный не работает
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
        self.cap.set(cv2.CAP_PROP_FPS, 30)
        if not self.cap.isOpened():
            print("[car] Не удалось открыть камеру в конструкторе")
            raise RuntimeError("Не удалось открыть камеру")
        else:
            print("[car] ✅ Камера успешно открыта")
        self.frame_count = 0
        self.frame_queue = queue.Queue(maxsize=1)
        self.running = True
        self.thread = threading.Thread(target=self._capture_frames, daemon=True)
        self.thread.start()

    def _capture_frames(self):
        while self.running:
            ret, frame = self.cap.read()
            if not ret:
                print("[car] Ошибка чтения кадра")
                break
            frame_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            if self.frame_queue.full():
                try:
                    self.frame_queue.get_nowait()
                except queue.Empty:
                    pass
            self.frame_queue.put((frame_rgb, self.frame_count))
            self.frame_count += 1

    async def recv(self):
        print(f"[car] >>> Кадр {self.frame_count} запрошен для WebRTC")
        frame_rgb, frame_count = await asyncio.get_event_loop().run_in_executor(
            None, self.frame_queue.get
        )
        video_frame = VideoFrame.from_ndarray(frame_rgb, format="rgb24")
        video_frame.pts = frame_count
        video_frame.time_base = Fraction(1, 30)
        return video_frame

    def stop(self):
        print("[car] >> CameraVideoTrack.stop() вызван")
        self.running = False
        if hasattr(self, 'thread') and self.thread.is_alive():
            self.thread.join(timeout=1.0)
        if self.cap and self.cap.isOpened():
            self.cap.release()
            print("[car] Камера освобождена, ждем 2 секунды")
            time.sleep(2)
        else:
            print("[car] Камера уже была освобождена или не была открыта")
        super().stop()
        print("[car] CameraVideoTrack.stop() завершён")

async def main():
    print(f"[car] Подключение к сигналинговому серверу: {SIGNALING_URL}")
    async with websockets.connect(SIGNALING_URL) as ws:
        await ws.send(json.dumps({"type": "register", "id": CAR_ID}))
        print(f"[car] Зарегистрирован как '{CAR_ID}'")

        pc = None
        camera_track = None
        candidate_buffer = []

        async def close_pc():
            nonlocal pc, camera_track
            if pc:
                for sender in pc.getSenders():
                    if sender.track:
                        try:
                            sender.track.stop()
                        except Exception as e:
                            print(f"[car] Ошибка при stop() трека: {e}")
                await pc.close()
                pc = None
                print("[car] PeerConnection закрыт")
            

        async for msg in ws:
            try:
                data = json.loads(msg)
                if data["type"] == "offer":
                    await close_pc()
                    candidate_buffer = []

                    pc = RTCPeerConnection(
                        configuration=RTCConfiguration(
                            iceServers=[
                                RTCIceServer(urls="stun:stun.l.google.com:19302"),
                                RTCIceServer(
                                    urls="turn:openrelay.metered.ca:80",
                                    username="openrelayproject",
                                    credential="openrelayproject"
                                )
                            ]
                        )
                    )

                    @pc.on("iceconnectionstatechange")
                    def on_ice_state():
                        print(f"[car] 🔄 ICE-состояние: {pc.iceConnectionState}")

                    @pc.on("signalingstatechange")
                    def on_sig_change():
                        print(f"[car] 📶 Состояние сигналинга: {pc.signalingState}")

                    @pc.on("icecandidate")
                    async def on_icecandidate(event):
                        if event.candidate:
                            msg = {
                                "type": "candidate",
                                "from": CAR_ID,
                                "to": data["from"],
                                "candidate": event.candidate.to_sdp(),
                                "sdpMid": event.candidate.sdpMid,
                                "sdpMLineIndex": event.candidate.sdpMLineIndex,
                            }
                            await ws.send(json.dumps(msg))

                    
                    print("[car] !!! Пытаемся создать CameraVideoTrack")
                    try:
                        camera_track = CameraVideoTrack()
                        pc.addTrack(camera_track)
                        print("[car] Трек камеры добавлен")
                    except Exception as e:
                        print(f"[car] Ошибка создания трека камеры: {e}")
                        continue

                    offer = RTCSessionDescription(sdp=data["sdp"], type=data["type"])
                    await pc.setRemoteDescription(offer)
                    print("[car] Установлено удалённое описание (offer)")

                    answer = await pc.createAnswer()
                    await pc.setLocalDescription(answer)
                    print("[car] Установлено локальное описание (answer)")

                    msg = {
                        "type": "answer",
                        "from": CAR_ID,
                        "to": data["from"],
                        "sdp": pc.localDescription.sdp
                    }
                    await ws.send(json.dumps(msg))
                    print("[car] Answer отправлен")

                    if candidate_buffer:
                        for cand in candidate_buffer:
                            candidate = candidate_from_sdp(cand["candidate"])
                            candidate.sdpMid = cand.get("sdpMid", "")
                            candidate.sdpMLineIndex = cand.get("sdpMLineIndex", 0)
                            await pc.addIceCandidate(candidate)
                        candidate_buffer.clear()

                elif data["type"] == "candidate":
                    candidate = candidate_from_sdp(data["candidate"])
                    candidate.sdpMid = data.get("sdpMid", "")
                    candidate.sdpMLineIndex = data.get("sdpMLineIndex", 0)

                    if pc is not None and pc.remoteDescription is not None:
                        await pc.addIceCandidate(candidate)
                        print("[car]  Кандидат добавлен")
                    else:
                        candidate_buffer.append(data)

            except Exception as e:
                print(f"[car] Ошибка обработки сообщения: {str(e)}")

if __name__ == "__main__":
    asyncio.run(main())
