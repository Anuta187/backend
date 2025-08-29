from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Request
from fastapi.middleware.cors import CORSMiddleware
import uuid
import asyncio

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"]
)

clients = {}
peer_ids = {}

@app.websocket("/ws")
async def signaling_endpoint(websocket: WebSocket):
    await websocket.accept()
    peer_id = str(uuid.uuid4())
    print(f"[Server] Новое подключение: {peer_id}")
    custom_id = None

    try:
        while True:
            try:
                message = await websocket.receive_json()
            except WebSocketDisconnect:
                raise
            except Exception as e:
                if "disconnect" in str(e).lower():
                    raise WebSocketDisconnect(code=1001, reason="Client disconnected")
                print(f"[Server] Ошибка при чтении сообщения: {str(e)}")
                continue

            #регистрация клиента
            if message.get("type") == "register" and "id" in message:
                custom_id = message["id"]
                
                if custom_id in clients:
                    try:
                        old_ws = clients[custom_id]
                        if old_ws != websocket:
                            await old_ws.close(code=4000, reason="Duplicate connection")
                    except Exception:
                        pass
                    finally:
                        if custom_id in clients and clients[custom_id] == old_ws:
                            del clients[custom_id]
                
                clients[custom_id] = websocket
                peer_ids[peer_id] = custom_id
                print(f"[Server] Зарегистрирован клиент '{custom_id}'")
                continue

            if "type" not in message:
                print(f"[Server] Неполное сообщение: {message}")
                continue

            sender_id = peer_ids.get(peer_id)
            if not sender_id:
                print(f"[Server] Неизвестный отправитель: peer_id {peer_id}")
                continue

            message["from"] = sender_id
            target_id = message.get("to")

            if not target_id:
                print(f"[Server] Отсутствует получатель: {message}")
                continue
                
            if target_id in clients:
                try:
                    await clients[target_id].send_json(message)
                    print(f"[Server] {message['type']} переслано от {sender_id} к {target_id}")
                except Exception as e:
                    print(f"[Server] Ошибка отправки {target_id}: {str(e)}")
                    if target_id in clients and clients[target_id] != websocket:
                        del clients[target_id]
            else:
                print(f"[Server] Цель '{target_id}' не найдена")

    except WebSocketDisconnect as e:
        print(f"[Server] Отключение: {peer_id} ({custom_id}), код: {e.code}, причина: {e.reason}")
    except Exception as e:
        print(f"[Server] Необработанная ошибка: {str(e)}")
    finally:
        disconnected_id = peer_ids.pop(peer_id, None)
        if disconnected_id and disconnected_id in clients and clients[disconnected_id] == websocket:
            del clients[disconnected_id]
            print(f"[Server] Отключен клиент '{disconnected_id}'")


@app.post("/command")
async def receive_command(request: Request):
    body = await request.body()
    command = body.decode("utf-8")
    print(f"[Server] Команда получена: {command}")
    return {"status": "ok"}