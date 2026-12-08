# from flask import Flask, render_template, jsonify, request
# from flask_socketio import SocketIO
# from flask_cors import CORS
# import threading, time, os
# from acr1281_reader import ACR1281Service

# app = Flask(__name__)
# CORS(app)   #Cross-Origin Resource Sharing
# socketio = SocketIO(app, cors_allowed_origins="*", async_mode='threading')
# service = ACR1281Service()


# @app.route('/')
# def index(): return render_template('index.html')

# @app.route('/api/status')
# def status(): return jsonify(service.get_status())

# # @app.route('/api/scan')
# # def scan(): 
# #     return jsonify(service.scan_card() or {"status": "no_card"})


# @app.route('/api/card', methods=['POST', 'OPTIONS'])
# def receive_card():
#     if request.method == 'OPTIONS':
#         return '', 200
#     data = request.get_json()
#     print("Received Card Data:", data)
#     return jsonify(service.scan_card() or {"status": "no_card"})


# @socketio.on('connect')
# def handle_connect():
#     socketio.emit('reader_status', service.get_status())
#     if service.last_card:
#         socketio.emit('card_detected', service.last_card)

# def background_loop():
#     last_emitted_uid = None
#     while True:
#         card = service.scan_card()
#         if card:
#             if card['uid'] != last_emitted_uid:
#                 socketio.emit('card_detected', card)
#                 last_emitted_uid = card['uid']
#         else:
#             if last_emitted_uid is not None:
#                 socketio.emit('waiting_for_card', {})
#                 last_emitted_uid = None
#         time.sleep(0.5)


# if __name__ == '__main__':
#     # Thread ek hi baar start
#     if os.environ.get("WERKZEUG_RUN_MAIN") == "true" or not app.debug:
#         threading.Thread(target=background_loop, daemon=True).start()

#     socketio.run(app, host='127.0.0.1', port=5000)


from flask import Flask, render_template, jsonify, request
from flask_socketio import SocketIO, emit
from flask_cors import CORS
import threading, time, os
import psycopg2
from acr1281_reader import ACR1281Service
from authCard import *

app = Flask(__name__)
CORS(app)
socketio = SocketIO(app, cors_allowed_origins="*", async_mode='threading')
service = ACR1281Service()
auth = SecureAuth()
scan_lock = threading.Lock()          # reader ko ek time par ek hi thread use kare


def get_db_connection():
    db_conn = psycopg2.connect(
        dbname="smartcard", 
        user="postgres", 
        password="postgres@1502",  # <-- Yahan apna sahi password daalein
        host="localhost",
        port=5432
    )
    return db_conn


@app.route('/')
def index():
    return render_template('index.html')


@app.route('/api/status')
def status():
    return jsonify(service.get_status())


@app.route('/api/card', methods=['POST'])
def receive_card():
    # Scan nahi karte, sirf background loop ka last result dete hain
    data = request.get_json(silent=True) or {}
    print("Received Card Data:", data)
    return jsonify({"status": "ok", "card": service.last_card})
    

@app.route('/api/userdata')  # Api me UserData
def get_userdata():
    if service.last_card:
        userdata = service.last_card.get('userdata') or service.last_card.get('scosta_info') or service.last_card
        return jsonify({
            "status": "success",
            "userdata": userdata,
            "card_active": True,
            "card": service.last_card
        })
    return jsonify({"status": "waiting", "userdata": None, "card_active": False})


@app.route('/api/users/<user_id>/files')
def list_user_files(user_id):
    db_conn = None
    cursor = None
    
    try:
        db_conn = get_db_connection()
        cursor = db_conn.cursor()
        cursor.execute("SELECT * FROM cards WHERE uid = %s", (user_id,))
        rows = cursor.fetchall()
        
        if not rows:
            return jsonify({"status": "error", "message": "No User in DB!", "files": []})
        # 1. Reader se connect karo
        reader = service.get_reader()
        if not reader:
            return jsonify({"status": "error", "message": "Reader not connected", "files": []})
        conn = reader.createConnection()
        conn.connect()
        # 2. Files verify karo aur list receive karo
        files = service.Verify_and_create_mf(conn, db_conn, user_id)
        # 3. YAHAN RETURN KARNA ZAROORI THA (Isi wajah se 500 error aa raha tha)
        return jsonify({"status": "success", "files": files})
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)})
    finally:
        # Yahan fix kiya hai - connection hamesha band hoga
        if cursor:
            cursor.close()
        if db_conn:
            db_conn.close()

@app.route('/api/users/<user_id>/files/<file_id>', methods=['DELETE'])
def list_user_delete_file(user_id, file_id):
    
    data = request.get_json(silent=True) or {}
    pin = str(data.get("pin", "")).strip()
    if not pin:
        return jsonify({"status": "error", "message": "PIN required"}), 400
    with scan_lock:
        temp_conn = None
        try:
            if service.conn:
                conn = service.conn
            else:
                reader = service.get_reader()
                if not reader:
                    return jsonify({"status": "error", "message": "Reader not connected", "files": []}), 400
                temp_conn = reader.createConnection()
                temp_conn.connect()
                conn = temp_conn
            # 1. Pehle Card par PIN verify karo
            pin_ok, pin_msg = auth.verify_pin(conn, pin=pin, pin_no=0x01)
            if not pin_ok:
                return jsonify({"status": "error", "message": pin_msg}), 401
            # 2. PIN sahi hai -> Ab file delete karo
            is_deleted = service.delete_file(conn, file_id)
            if is_deleted:
                return jsonify({"status": "success", "message": f"File {file_id} deleted successfully."})
            return jsonify({"status": "error", "message": f"Failed to delete file {file_id}."}), 400
        except Exception as e:
            return jsonify({"status": "error", "message": str(e)}), 500
        finally:
            if temp_conn:
                try:
                    temp_conn.disconnect()
                except Exception:
                    pass
    

@socketio.on('connect')
def handle_connect():
    # emit('reader_status', service.get_status())
    # if service.last_card:
    #     emit('card_detected', service.last_card)
    try:
        emit('reader_status', service.get_status())
        if service.last_card:
            emit('card_detected', service.last_card)
    except Exception as e:
        emit('reader_status', {'connected': False, 'error': str(e)})


def background_loop():
    last_uid = None
    last_status = None
    while True:
        try:
            st = service.get_status()
            if st != last_status:                       # status badla to turant bhejo
                socketio.emit('reader_status', st)
                last_status = st

            # ========================================================
            # 🛡️ MF Authentication (Sabse Pehle Authentication)
            # ========================================================
            with scan_lock:
                # 1. Jab naya card tap ho (last_uid None ho), tabhi Auth chalao
                if last_uid is None:
                    reader = service.get_reader()
                    if not reader:
                        time.sleep(0.5)
                        continue
                    conn = reader.createConnection()

                    try:
                        conn.connect()
                        success, auth_msg = auth.authenticate_card(conn, key_no=0x01)
                    except Exception:
                        # Card nahi hai (Reader idle hai)
                        continue
                    finally:
                        try:
                            conn.disconnect()  # Zaroori: scan_card se pehle band karo
                        except Exception:
                            pass

                    if not success:
                        print(f"🚫 Card NAKLI / Auth Fail ({auth_msg}) - Card hatao")
                        time.sleep(1)
                        continue
                    print("✅ Card ASLI hai - Ab SELECT / READ kar sakte ho")
            card = service.scan_card()
            # User ka Data

            if card and card.get('userdata'):
                if card['uid'] != last_uid:
                    socketio.emit('card_detected', card)
                    last_uid = card['uid']
            else:
                if last_uid is not None:
                    socketio.emit('waiting_for_card', {})
                    last_uid = None
        except Exception as e:
            print("Loop error:", e)
            time.sleep(2)
        time.sleep(0.5)

    
if __name__ == '__main__':
    threading.Thread(target=background_loop, daemon=True).start()
    socketio.run(app, host=os.environ.get('HOST', '0.0.0.0'), port=5000, allow_unsafe_werkzeug=True)
    # allow_unsafe_werkzeug = Only For Testing / Development me use krna, Not for Production

#   → threading.Thread(target=background_loop) start
#   → background_loop() alag thread me chalne lagta hai
#   → socketio.run() main thread me server chalata hai