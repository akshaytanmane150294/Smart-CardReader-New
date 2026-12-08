from Crypto.Cipher import DES3
    
# Secret Key (Reader side): 16 Bytes (2-Key 3DES)
# Card ke EF 0002 mein bhi yahi Key No. 0x01 honi chahiye
AUTH_SECRET_KEY = bytes.fromhex("055AF01EB8097ED2CA071816B904D5F9")

class SecureAuth:
    def __init__(self, conn=None):
        self.conn = conn  # self.conn = tumhara ACR1281 wala connection

    def authenticate_card(self, conn, key_no=0x01):
        """
        ISO 7816-4 INTERNAL AUTHENTICATE (Card Genuine Check)
        Returns: (True, "Genuine") ya (False, Error Reason)
        """
        try:
            print("\n" + "="*45)
            print("[AUTH] Starting Internal Authentication...")
            # 1. Parent MF select karo (Taaki context sahi rahe)
            MF_data, sw1, sw2 = conn.transmit([0x00, 0xA4, 0x00, 0x00, 0x02, 0x3F, 0x00])
            print(f'({sw1:02X} {sw2:02X})- 3F00')

                    # # (Sirf 1 baar testing me 3F02 aur MF ko Activate karne ke liye)
                    # conn.transmit([0x00, 0xA4, 0x00, 0x00, 0x02, 0x3F, 0x02])
                    # data, sw1, sw2 = conn.transmit([0x00, 0x44, 0x00, 0x0C, 0x02, 0x3F, 0x02])
                    # print(f'({sw1:02X} {sw2:02X})- 3F02')

                    # conn.transmit([0x00, 0xA4, 0x00, 0x00, 0x02, 0x3F, 0x00])
                    # data, sw1, sw2 = conn.transmit([0x00, 0x44, 0x00, 0x0C, 0x02, 0x3F, 0x00])  
            
            # STEP 0 : MSE RESTORE
            data, sw1, sw2 = conn.transmit([0x00, 0x22, 0xF3, 0x01])
            print(f"[MSE RESTORE]: {sw1:02X} {sw2:02X}")
            
            # 2. STEP 1: GET CHALLENGE (00 84 00 00 08)
            # Reader -> Card: 8-byte random number do
            apdu_challenge = [0x00, 0x84, 0x00, 0x00, 0x08]
            data, sw1, sw2 = conn.transmit(apdu_challenge)

            if sw1 != 0x90 or sw2 != 0x00:
                print(f"[AUTH FAIL]: GET CHALLENGE rejected ({sw1:02X} {sw2:02X})")
                return False, f"GET CHALLENGE failed ({sw1:02X} {sw2:02X})"

            challenge = bytes(data)
            print(f"[AUTH] Card Challenge: Status :- {sw1:02X} {sw2:02X} {challenge.hex().upper()}")
            
            
            # 3. STEP 2: INTERNAL AUTHENTICATE (00 88 00 <key_no> 08 <challenge> 08)
            # Reader -> Card: Is challenge ko Key No. 1 se encrypt karke wapas do
            #"Is Challenge ko apni Key No. 1 se Lock karke do"
            apdu_auth = [0x00, 0x88, 0x00, key_no, len(challenge)] + list(challenge) + [0x08]
            data, sw1, sw2 = conn.transmit(apdu_auth)

            print(f'[INTERNAL AUTHENTICATE  Key No. 1]--({sw1:02X} {sw2:02X})')
            
            if sw1 != 0x90 or sw2 != 0x00:
                if sw1 == 0x6A and sw2 == 0x88:
                    msg = "Key No. 01 NOT found in EF02"
                elif sw1 == 0x69 and sw2 == 0x85: 
                    msg = "Key found but Internal Auth permission disabled"
                else:
                    msg = f"INTERNAL AUTH rejected ({sw1:02X} {sw2:02X})"
                print(f"[AUTH FAIL]: {msg}")
                return False, msg

            encrypted_resp = bytes(data)
            print(f"[AUTH] Card Cryptogram: {encrypted_resp.hex().upper()}")
            
            # 4. STEP 3: Reader Side Verification (3DES Decrypt)
            iv = bytes(8)  # Standard 8 Null Bytes (00 00 00 00 00 00 00 00)
            cipher = DES3.new(AUTH_SECRET_KEY, DES3.MODE_CBC, iv) # Yha pe Auth Card Key No 01 use ho  ka 
            decrypted = cipher.decrypt(encrypted_resp)
            print(f"[Decrypted] :- {decrypted.hex().upper()}")

            # Compare karo
            if decrypted == challenge:
                print("✅ [AUTH SUCCESS]: Card is GENUINE (Asli Card Verified!)")
                print("="*45 + "\n")
                return True, "Genuine Card Verified"
            else:
                print("❌ [AUTH FAILED]: CLONED / FAKE CARD! Decrypted != Challenge")
                print("="*45 + "\n")
                return False, "Cloned Card Detected"
            
        except Exception as e:
            print(f"[AUTH EXCEPTION]: {e}")
            return False, str(e)


    # ========================================================
    #                   PIN Verification
    # ========================================================
    def verify_pin(self, conn,  pin="1234", pin_no=0x01):
        conn.transmit([0x00, 0xA4, 0x00, 0x00, 0x02, 0x3F, 0x00])  # Select MF
        pin_bytes = pin.encode("ascii")

        apdu = [0x00, 0x20, 0x00, pin_no, len(pin_bytes)] + list(pin_bytes)
        data, sw1, sw2 = conn.transmit(apdu)
        
        if sw1 == 0x90 and sw2 == 0x00:
            return True, "PIN Verified"
        elif sw1 == 0x63 and (sw2 & 0xF0) == 0xC0:
            retries_left = sw2 & 0x0F
            return False, f"Wrong PIN! {retries_left} tries left"
        elif sw1 == 0x69 and sw2 == 0x83:
            return False, "PIN Blocked (3 wrong tries)"
        return False, f"PIN Verify Failed ({sw1:02X} {sw2:02X})"