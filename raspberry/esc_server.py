from flask import Flask, request
import RPi.GPIO as GPIO
import time

app = Flask(__name__)

#Настройка GPIO
ESC_PIN = 18       
SERVO_PIN = 17     

GPIO.setmode(GPIO.BCM)
GPIO.setup(ESC_PIN, GPIO.OUT)
GPIO.setup(SERVO_PIN, GPIO.OUT)

esc_pwm = GPIO.PWM(ESC_PIN, 50)
servo_pwm = GPIO.PWM(SERVO_PIN, 50)

esc_pwm.start(0)
servo_pwm.start(7.5)  # Центр по умолчанию


def set_esc_speed(percent):
    pulse_width = 5 + (percent * 5 / 100)
    esc_pwm.ChangeDutyCycle(pulse_width)

def set_servo_position(direction):
    if direction == 'left':
        servo_pwm.ChangeDutyCycle(10) 
    elif direction == 'right':
        servo_pwm.ChangeDutyCycle(5)   
    else:
        servo_pwm.ChangeDutyCycle(7.5)  

@app.route('/command', methods=['POST'])
def control():
    cmd = request.data.decode('utf-8').strip().lower()
    print(f"[COMMAND] Получено: {cmd}")

    if cmd == "forward":
        set_esc_speed(30)
    elif cmd == "back":
        set_esc_speed(10)
    elif cmd == "left":
        set_servo_position("left")
    elif cmd == "right":
        set_servo_position("right")
    else:
        print(f"[WARNING] Неизвестная команда: {cmd}")
        return "unknown command", 400

    return "ok", 200

if name == "__main__":
    try:
        print("[SERVER] Запуск Flask-сервера на 0.0.0.0:8000")
        app.run(host="0.0.0.0", port=8000)
    except KeyboardInterrupt:
        print("[SERVER] Завершение работы...")
    finally:
        esc_pwm.stop()
        servo_pwm.stop()
        GPIO.cleanup()