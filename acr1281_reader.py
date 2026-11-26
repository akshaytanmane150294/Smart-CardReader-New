# acr_reader.py - Part 1
import io
from PIL import Image
from smartcard.System import readers
from smartcard.util import toHexString

class ACR1281Service:
    def __init__(self):
        self.last_uid = None
        self.last_card = None # Ek hi jagah sab data rakhenge
        self.reader = None     # Reader cache
        self.conn = None       # Active Card Connection cache

    def list_readers(self):
        try:
            return [str(r) for r in readers()]
        except:
            return []


    # Reader ko dhoondhne ka logic, sirf ACR1281 ya ACS wale, SAM slot ignore
    def get_reader(self):
        """Sirf ACR1281 dhoondo, Broadcom internal nahi"""
        # for r in readers():
        #     name = str(r).upper()
        #     if "ACR128" in name or "ACS" in name:
        #         if "SAM" not in name: # SAM slot ignore
        #             return r
        # return None

        all_r = readers()
        # Pehle PICC (Contactless tap antenna) dhoondo
        for r in all_r:
            name = str(r).upper()
            if ("ACR128" in name or "ACS" in name) and ("PICC" in name or "00 01" in name):
                return r
        # Agar PICC na mile to koi bhi non-SAM ACR1281
        for r in all_r:
            name = str(r).upper()
            # if ("ACR128" in name or "ACS" in name) and "SAM" not in name:
            if ("ACR128" in name or "ACS" in name) and "SAM" not in name and "00 02" not in name:
                return r
        return None

    # Reader status check karo
    def get_status(self):
        r = self.get_reader()
        return {
            "connected": r is not None,
            "device": str(r) if r else "ACR1281 Not Connected",
            "readers": self.list_readers()
        }

    # Card UID read karne ka logic
    def read_uid(self):
        reader = self.get_reader()
        if not reader:
            return None
        conn = reader.createConnection()
        try:
            conn.connect()
            # FF CA 00 00 00 = Get UID
            data, sw1, sw2 = conn.transmit([0xFF, 0xCA, 0x00, 0x00, 0x00])
            if sw1 == 0x90 and sw2 == 0x00:
                uid_hex = ''.join(f'{b:02X}' for b in data)
                return {
                    "uid": uid_hex,
                    "uid_formatted": ':'.join(f'{b:02X}' for b in data),
                    "atr": toHexString(conn.getATR()),
                    "conn": conn # connection open rakho agle step ke liye
                }
        except:
            pass
        finally:
            # conn yahan close mat karo, agle function me karenge
            pass
        return None

    # =========================================================================
    # 1. MF (3F00) CHECK & CREATE
    # =========================================================================
    def check_mf_exists(self, conn):
        """Card me MF (3F00) select karke check karta hai ki MF bana hai ya nahi"""
        try:
            # SELECT MF: 00 A4 00 00 02 3F 00
            apdu = [0x00, 0xA4, 0x00, 0x00, 0x02, 0x3F, 0x00]
            data, sw1, sw2 = conn.transmit(apdu)
            return sw1 == 0x90 and sw2 == 0x00
        except Exception as e:
            print(f"[MF Check Error]: {e}")
            return False


    def create_mf(self, conn):
        """Agar MF nahi hai to new MF create karta hai"""
        try:
            # fcp_df = "621482013883023F018A01018C087FFF000000000000"
            # fcp_bytes = bytes.fromhex(fcp_df)

            fcp_hex = "621482013883023F008A01018C087FFF000000000000"
            fcp_bytes = bytes.fromhex(fcp_hex)
            
            apdu = [0x00, 0xE0, 0x00, 0x00, len(fcp_bytes)] + list(fcp_bytes)
            # data, sw1, sw2 = conn.transmit([0x00, 0xA4, 0x00, 0x0C, 0x02, 0x3F, 0x00])
            data, sw1, sw2 = conn.transmit(apdu)
            print(f"{sw1:02X} {sw2:02X}")

            
            if (sw1 == 0x90 and sw2 == 0x00) or (sw1 == 0x6A and sw2 == 0x89):
                print("[MF Create] Success / Already Created: 90 00")
                return True
            else:
                print(f"[MF Create Failed]: {sw1:02X} {sw2:02X}")
                return False
        except Exception as e:
            print(f"[MF Create Error]: {e}")
            return False

    # =========================================================================
    # 2.  6-FILES KI CHECKING AUR CREATION LOGIC
    # =========================================================================
    def check_file_exists(self, conn, file_id_hex):
        """Kisi bhi specific file ko check karna (90 00 = Exists)"""
        try:
            fid = bytes.fromhex(file_id_hex)
            apdu = [0x00, 0xA4, 0x00, 0x00, 0x02, fid[0], fid[1]]
            data, sw1, sw2 = conn.transmit(apdu)
            return sw1 == 0x90 and sw2 == 0x00
        except:
            return False

    def create_file_common(self, conn, file_id_hex, fcp_hex):
        """Koi bhi DF ya EF file create karna"""
        try:
            # Pehle wapas MF select karo taaki root folder me file bane
            conn.transmit([0x00, 0xA4, 0x00, 0x00, 0x02, 0x3F, 0x00])
            fcp_bytes = bytes.fromhex(fcp_hex)
            apdu = [0x00, 0xE0, 0x00, 0x00, len(fcp_bytes)] + list(fcp_bytes)
            data, sw1, sw2 = conn.transmit(apdu)
            print(f"{sw1:02X} {sw2:02X}")
            
            if (sw1 == 0x90 and sw2 == 0x00) or (sw1 == 0x6A and sw2 == 0x89):
                return True
            return False
        except Exception as e:
            print(f"Error creating file {file_id_hex}: {e}")
            return False

    # =========================================================================
    # 3. Data Uploading LOGIC
    # =========================================================================
    def write_file_data(self, conn, file_id_hex, data_bytes, sfi=None):
        """
        Smart card file me data upload/write karne ka function
        :param conn: Active card connection
        :param file_id_hex: File ID jaise "0004", "0005"
        :param data_bytes: Jo data write karna hai (bytes format me)
        :param sfi: Short File ID jaise 4 (optional)
        """
        try:
            # Step 1: Root (MF) select karo
            conn.transmit([0x00, 0xA4, 0x00, 0x00, 0x02, 0x3F, 0x00])

            # Step 2: Target File select karo (agar bina SFI ke write karna ho)
            fid = bytes.fromhex(file_id_hex)
            
            sfi = fid[1]
            data, sw1, sw2 = conn.transmit([0x00, 0xA4, 0x00, 0x00, 0x02, fid[0], fid[1]])
            print(f"[Write] File Select: File id {file_id_hex} : Status {sw1:02X} {sw2:02X}")

            if sw1 != 0x90 and sw2 != 0x00:
                print(f"[Write Failed] File Select: {sw1:02X} {sw2:02X}")
                return False

            # Step 3: Chunk loop (Har baar max 240 bytes write karenge)
            CHUNK_SIZE = 240  # 0xF0 safe limit
            offset = 0
            total_len = len(data_bytes)
            while offset < total_len:
                chunk = data_bytes[offset : offset + CHUNK_SIZE]
                # Offset calculation:
                # Agar SFI use kar rahe hain aur offset < 256 bytes hai:
                if sfi is not None and offset < 256:
                    p1 = 0x80 | sfi   # e.g., 0x84 for SFI 4
                    p2 = offset & 0xFF
                else:
                    # 256 bytes ke baad standard 2-byte offset:
                    p1 = (offset >> 8) & 0xFF  # High byte
                    p2 = offset & 0xFF         # Low byte
                # UPDATE BINARY APDU: 00 D6 P1 P2 Lc [Chunk Data]
                apdu = [0x00, 0xD6, p1, p2, len(chunk)] + list(chunk)
                data, sw1, sw2 = conn.transmit(apdu)
                print(f"[Write] Offset {offset}: {sw1:02X} {sw2:02X}")
                if sw1 != 0x90 or sw2 != 0x00:
                    print(f"[Write Failed] Offset {offset}: {sw1:02X} {sw2:02X}")
                    return False
                offset += len(chunk)
            print(f"[Write Success] File {file_id_hex}: Total {total_len} bytes written successfully!")
            return True
        except Exception as e:
            print(f"[Write Error]: {e}")
            return False

    # =========================================================================
    # 4. Check all 6 Files Exists
    # =========================================================================
    def check_all_6_files(self, conn):
        """Saari 6 files ka status check karta hai"""
        # File ID mappings
        file_defs = [
            {"name": "01", "fid": "0001", "desc": "Pin"},
            {"name": "02", "fid": "0002", "desc": "Keys"},
            {"name": "03", "fid": "0003", "desc": "File Permission"},
            {"name": "04", "fid": "0004", "desc": "Profile Data"},
            {"name": "05", "fid": "0005", "desc": "Other Data"},
            {"name": "06", "fid": "0006", "desc": "Fingerprint"},
            {"name": "07", "fid": "0007", "desc": "User Data"},
            {"name": "08", "fid": "0008", "desc": "Biometric"},
            {"name": "09", "fid": "0009", "desc": "Complete Data"}
        ]
        status = {}
        for f in file_defs:
            # Pehle MF select karo fir file check karo
            conn.transmit([0x00, 0xA4, 0x00, 0x00, 0x02, 0x3F, 0x00])
            exists = self.check_file_exists(conn, f["fid"])
            status[f["name"]] = {
                "file_id": f["fid"],
                "desc": f["desc"],
                "exists": exists
            }
            print(f"File {f['name']} ({f['desc']}) [{f['fid']}]: {'EXISTS' if exists else 'NOT FOUND'}")
        return status

    # =========================================================================
    # 5. Data Buffer Creation
    # =========================================================================

    # TLV Bytes me Badlo
    def make_tlv(self, tag, data):
        # 1. Agar data already bytes hai (jaise decoded photo)
        if isinstance(data, (bytes, bytearray)):
            value = data
        else:
            # 2. Normal text field hai (Name, Roll, Dept)
            value = str(data if data is not None else "").encode('utf-8')

        length = len(value)
        if length < 256:
            return bytes([tag, len(value)]) + value  # Tag + Length + Value
        else:
            # 82 02 <Length 2 Bytes> + Value
            return bytes([tag, 0x82, (length >> 8) & 0xFF, length & 0xFF]) + value


    def build_profile_bytes(self, conn, fid, fcp, db_conn):
        """DB fields ko combine karke 5133 bytes ka buffer banata hai"""
        import base64
        buf = bytearray()

        roll_no = "ROLL2021002"
        cur = db_conn.cursor()
        cur.execute("SELECT * FROM cards WHERE roll_no = %s", (roll_no,))
        row = cur.fetchone()
        
        tlv_data = b""
        tlv_data += self.make_tlv(0x01, row[1])  # UID
        tlv_data += self.make_tlv(0x02, row[2])  # ROLL
        tlv_data += self.make_tlv(0x03, row[3])  # Name
        tlv_data += self.make_tlv(0x04, row[4])  # Dept
        tlv_data += self.make_tlv(0x05, str(row[5]))  # DOB
        tlv_data += self.make_tlv(0x06, str(row[6]))  # DOJ
        tlv_data += self.make_tlv(0x07, str(row[7]))  # Validity
        tlv_data += self.make_tlv(0x08, row[8])  # Mobile
        tlv_data += self.make_tlv(0x09, row[9])  # Blood
        tlv_data += self.make_tlv(0x0A, row[10])  # Gender
        tlv_data += self.make_tlv(0x0B, row[11]) # user_id
        tlv_data += self.make_tlv(0x0C, row[12]) # Authority
        tlv_data += self.make_tlv(0x0D, row[13]) # ATR
        tlv_data += self.make_tlv(0x0E, base64.b64decode(row[14])) # photo


        print(f"Total Profile Data Size  = {len(tlv_data)} Bytes")  # ~ 220 Bytes aayega
        # print(tlv_data.hex())
        # print(list(tlv_data))
        hex_tlv_data = list(tlv_data)
        return hex_tlv_data
    

    def build_biometric_bytes(self, conn, fid, fcp, db_conn):
        """DB ka data smart card ki EF files me write karta hai"""
        import base64
        cur = db_conn.cursor()
        cur.execute("SELECT * FROM fingerprints WHERE uid = %s", ("04B4C3D2E6F8A9",))
        row = cur.fetchone()
        
        tlv_data = b""
        tlv_data += self.make_tlv(0x01, row[1])  # UID
        tlv_data += self.make_tlv(0x0F, base64.b64decode(row[5]))  # Fingerprint Template - TEXT hai to make_tlv hi chalega
        tlv_data += self.make_tlv(0x10, base64.b64decode(row[4]))  # Signature - TEXT hai
        
        print(f"Total Biometric Data Size = {len(tlv_data)} Bytes")
        # print(tlv_data.hex())
        # print(list(tlv_data))
        hex_tlv_data = list(tlv_data)
        return hex_tlv_data


    def write_from_db(self, conn, fid, fcp, db_conn):
        """DB ka data smart card ki EF files me write karta hai"""
        try:
            # 1. Complete Data Pack karo (5133 bytes)
            if fid == '0009':
                profile_bytes = self.build_profile_bytes(conn, fid, fcp, db_conn)

            # 2. Biometric Data Pack karo (5133 bytes)
            elif fid == '0008':
                profile_bytes = self.build_biometric_bytes(conn, fid, fcp, db_conn)

            # 2. File 0004 me write karo
            ok = self.write_file_data(conn, fid, profile_bytes)
            return ok
        except Exception as e:
            print(f"Error in write_from_db: {e}")
            return False    

    # =========================================================================
    # 5. Verify and Create MF 
    # =========================================================================
    # def Verify_and_create_mf(self, conn, db_conn):
    #     """
    #     Flow as per design:
    #     1. Check MF
    #     2. If NOT MF -> Create MF -> Create all 6 files -> Write user data
    #     3. If MF -> Check all 6 files (missing files create karo)
    #     """
    #     FCP_DEFS = {
    #         # ===== EF 01: PIN File (File ID: 0001 ) =====
    #         "01": ("0001", "6214820101830200018A01018C087FFF000000000000"),
    #         # ===== EF 02: Keys File (File ID: 0002 ) =====
    #         "02": ("0002", "6214820101830200028A01018C087FFF000000000000"),
    #         # ===== EF 03: File Permission (File ID: 0003 ) =====
    #         "03": ("0003", "6214820101830200038A01018C087FFF000000000000"),
    #         # ===== EF 04: Profile Data (File ID: 0004 ) =====
    #         "04": ("0004", "6214820101830200048A01018C087FFF000000000000"),
    #         # ===== EF 05: Other Data (File ID: 0005 ) =====
    #         "05": ("0005", "6214820101830200058A01018C087FFF000000000000"),
    #         # ===== EF 06: Fingerprint (File ID: 0006 ) =====
    #         "06": ("0006", "6214820101830200068A01018C087FFF000000000000"),
    #         # ===== EF 07: User Data (File ID: 0007 ) =====
    #         "07": ("0007", "6212820101830200078002140D8A01018C020100"),
    #         # ===== EF 08: Biometric (File ID: 0008 ) =====
    #         "08": ("0008", "6212820101830200088002140D8A01018C020100"),
    #         # ===== EF 09: Complete Data (File ID: 0009 ) =====
    #         "09": ("0009", "6212820101830200098002140D8A01018C020100")
    #     }
    #     # Step 1: MF check karo
    #     mf_present = self.check_mf_exists(conn)
    #     formatted_files = []

    #     if not mf_present:
    #         print("\n[Card Flow]: MF NOT found! Creating New Card Architecture...")

    #         # Step 2: MF Create karo
    #         if not self.create_mf(conn):
    #             print("[Error]: MF creation failed!")
    #             return False

    #         # Step 3: Saari 6 files create karo
    #         print("[Card Flow]: Creating all 6 files...")

    #         for key, (fid, fcp) in FCP_DEFS.items():
    #             print(f"Creating File {key} ({fid})...")
    #             createdFile = self.create_file_common(conn, fid, fcp)
    #             if createdFile == True:
    #                 self.write_from_db(conn, fid, fcp, db_conn)
              
    #         return True
    #     else:
    #         print("\n[Card Flow]: MF -> YES (Present). Checking all 6 files...")
    #         # Step 5: Agar MF pehle se hai to saari 6 files check karo
    #         files_status = self.check_all_6_files(conn)
    #         formatted_files = []
    #         # Jo files nahi hain, unhe create karo
    #         for key, info in files_status.items():
    #             fid, fcp = FCP_DEFS[key]
    #             if not info["exists"]:
    #                 print(f"Missing file detected: {key} ({info['desc']}). Creating now...")
    #                 fid, fcp = FCP_DEFS[key]
    #                 createdFile = self.create_file_common(conn, fid, fcp)
    #                 if createdFile == True:
    #                     self.write_from_db(conn, fid, fcp, db_conn)
    #             # elif fid == "0008":
    #             #     self.write_from_db(conn, fid, fcp, db_conn)

    #             formatted_files.append({
    #                 "file_id": info["file_id"],
    #                 "name": f"File {key} - {info['desc']}",
    #                 "label": f"{info['desc']} • {'EXISTS' if info['exists'] else 'NOT FOUND'}",
    #                 "exists": info["exists"]
    #             })
    #         return formatted_files
    

    # =========================================================================
    # 5. Verify and Create MF 
    # =========================================================================
    def Verify_and_create_mf(self, conn, db_conn):
        """
        1. Check MF (3F00)
        2. Blank card hai to saari files create karega -> status: 'CREATED'
        3. MF pehle se hai to check karega:
        - Jo pehle se hai -> status: 'ALREADY EXISTS'
        - Jo missing thi aur bani -> status: 'CREATED'
        """
        FCP_DEFS = {
            "01": ("0001", "6214820101830200018A01018C087FFF000000000000", "Pin"),
            "02": ("0002", "6214820101830200028A01018C087FFF000000000000", "Keys"),
            "03": ("0003", "6214820101830200038A01018C087FFF000000000000", "File Permission"),
            "04": ("0004", "6214820101830200048A01018C087FFF000000000000", "Profile Data"),
            "05": ("0005", "6214820101830200058A01018C087FFF000000000000", "Other Data"),
            "06": ("0006", "6214820101830200068A01018C087FFF000000000000", "Fingerprint"),
            "07": ("0007", "6212820101830200078002140D8A01018C020100", "User Data"),
            "08": ("0008", "6212820101830200088002140D8A01018C020100", "Biometric"),
            "09": ("0009", "6212820101830200098002140D8A01018C020100", "Complete Data")
        }

        formatted_files = []

        # Step 1: MF check karo
        mf_present = self.check_mf_exists(conn)

        # -----------------------------------------------------------------
        # CASE 1: Card Blank hai (MF nahi mila) -> Saari nayi banengi
        # -----------------------------------------------------------------
        if not mf_present:
            print("\n[Card Flow]: MF NOT found! Creating New Card Architecture...")
            if not self.create_mf(conn):
                print("[Error]: MF creation failed!")
                return []

            for key, (fid, fcp, desc) in FCP_DEFS.items():
                print(f"Creating File {key} ({fid})...")
                created = self.create_file_common(conn, fid, fcp)
                if created:
                    self.write_from_db(conn, fid, fcp, db_conn)
                    status_text = "CREATED"
                else:
                    status_text = "FAILED"

                formatted_files.append({
                    "file_id": fid,
                    "name": f"File {key} - {desc}",
                    "label": f"{desc} • {status_text}",
                    "status": status_text,
                    "exists": created
                })

            return formatted_files

        # -----------------------------------------------------------------
        # CASE 2: MF pehle se hai -> Check karo kaunsi already hai, kaunsi banani hai
        # -----------------------------------------------------------------
        else:
            print("\n[Card Flow]: MF -> YES (Present). Checking all files...")
            files_status = self.check_all_6_files(conn)

            for key, (fid, fcp, desc) in FCP_DEFS.items():
                info = files_status.get(key, {})
                already_exists = info.get("exists", False)

                if already_exists:
                    # Pehle se maujood hai
                    status_text = "ALREADY EXISTS"
                    is_ok = True
                else:
                    # Missing thi, ab create karo
                    print(f"Missing file detected: {key} ({desc}). Creating now...")
                    created = self.create_file_common(conn, fid, fcp)
                    if created:
                        self.write_from_db(conn, fid, fcp, db_conn)
                        status_text = "CREATED"
                        is_ok = True
                    else:
                        status_text = "FAILED"
                        is_ok = False

                formatted_files.append({
                    "file_id": fid,
                    "name": f"File {key} - {desc}",
                    "label": f"{desc} • {status_text}",
                    "status": status_text,
                    "exists": is_ok
                })

            return formatted_files


    def parse_and_extract(self, raw_bytes):
            """Tumhara bytearray -> dict + photo"""
            raw = bytes(raw_bytes)
            # 1. Saare printable strings nikalo (len >= 2 taaki 'B+' miss na ho)
            strings = []
            temp = ""
            for b in raw:
                if 32 <= b <= 126:  # printable ASCII
                    temp += chr(b)
                else:
                    if len(temp) >= 2:  # <-- Yahan >= 2 kiya hai taaki B+ na chhoote
                        strings.append(temp.strip())
                    temp = ""
            if len(temp) >= 2:
                strings.append(temp.strip())
            # 2. Map karo - position se nahi, pattern se
            # Roll = 8-10 char, alphanumeric, P.. ya number se start
            # Date = / wala
            # Name = sabse lamba capital wala
            
            parsed = {
                "uid": strings[0] if len(strings) > 0 else None,
                "roll_no": strings[1] if len(strings) > 1 else None,
                "name": strings[2] if len(strings) > 2 else None,
                "department": strings[3] if len(strings) > 3 else None,
                "dob": strings[4] if len(strings) > 4 else None,
                "DateofJoining": strings[5] if len(strings) > 5 else None,
                "validity": strings[6] if len(strings) > 6 else None,
                "mobile": strings[7] if len(strings) > 7 else None,
                "blood_group": strings[8] if len(strings) > 8 else None,
                "gender": strings[9] if len(strings) > 9 else None,
                "user_id": strings[10] if len(strings) > 10 else None,
                "authority": strings[11] if len(strings) > 11 else None,
                "atr": strings[12] if len(strings) > 12 else None,
                "all_strings": strings
            }

            # 3. Photo nikalo (FF D8 se FF D9 tak)
            photo_bytes = None
            start = raw.find(b'\xff\xd8')
            if start != -1:
                end = raw.find(b'\xff\xd9', start)
                if end != -1:
                    photo_bytes = raw[start : end + 2]
                
            return parsed, photo_bytes


    def read_scosta_file(self, conn):
            """MF 3F00 -> SFI 4"""
            
            try:
                # # 1. MF Select
                conn.transmit([0x00, 0xA4, 0x00, 0x00, 0x02, 0x3F, 0x00])
                full_file = bytearray()
                offset = 0

                # # CHUNK = 0x80  # 128 byte ek baar me - safe hai
                CHUNK = 0xF0  # 240 byte ek baar me - safe hai
                TOTAL_SIZE = 5133 # tumhara size
                
                while offset < TOTAL_SIZE:
                    # P2 me offset ka low byte
                    p2 = offset & 0xFF

                    # Offset 256 se kam hai to SFI 4 se padho
                    if offset < 256:
                        p1 = 0x89  # 0x80 | 9
                        cmd = [0x00, 0xB0, p1, p2, CHUNK]
                    else:
                        # 256 ke baad SFI wala method fail hota hai
                        # Isliye bina SFI ke offset se padho
                        # P1 = offset ka high byte, P2 = low byte
                        p1 = (offset >> 8) & 0xFF
                        cmd = [0x00, 0xB0, p1, p2, CHUNK]
                    data, sw1, sw2 = conn.transmit(cmd)
                    # 6C = sahi length sw2 me hai
                    if sw1 == 0x6C:
                        cmd[-1] = sw2 # Le ko sahi karo
                        data, sw1, sw2 = conn.transmit(cmd)
                    # 90 00 = OK, 62 82 = file khatam
                    if sw1 == 0x90 or sw1 == 0x62:
                        full_file.extend(data)
                        offset += len(data)
                        # print(f"Read {len(data)} bytes, total {offset}/{TOTAL_SIZE}")
                        # Agar data CHUNK se kam aaya matlab file khatam
                        if len(data) < CHUNK:
                            break
                    else:
                        print(f"Read fail at offset {offset}: {sw1:02X} {sw2:02X}")
                        break
                    # hatana hai, isse loop ruk jayega
                print(f"Final size: {len(full_file)} bytes")
                return full_file
            except Exception as e:
                print(f"Read error: {e}")
                return None


    # =========================================================================
    # 5. Scan Card and Get UID (Card number)
    # =========================================================================

    def scan_card(self):
        # 1. Reader cache karo (agar pehle se nahi hai)
        if not self.reader:
            self.reader = self.get_reader()
            if self.reader:
                print(f"[ACR1281] Reader Connected: {self.reader}")
            else:
                return None

        # 2. Agar Card pehle se connected hai, to sirf check karo ki card abhi bhi rakha hai ya nahi
        if self.conn and self.last_card:
            try:
                # Lightweight ping (Get UID) - RF field reset nahi hogi
                # Card ka UID (Card number) nikalne ka command
                data, sw1, sw2 = self.conn.transmit([0xFF, 0xCA, 0x00, 0x00, 0x00])
                if sw1 == 0x90 and sw2 == 0x00:
                    return self.last_card  # Wahi card abhi bhi rakha hai, instant return (0ms delay)
            except Exception:
                # Transmit fail hua matlab user ne card utha liya
                print(f"[ACR1281] Card Removed from reader.")
                try: self.conn.disconnect()
                except: pass
                self.conn = None
                self.last_uid = None
                self.last_card = None
                return None

        # 3. Naya card tap hua hai ya reader idle hai
        conn = self.reader.createConnection()
        try:
            conn.connect()
            data, sw1, sw2 = conn.transmit([0xFF, 0xCA, 0x00, 0x00, 0x00])
            if sw1 != 0x90:
                conn.disconnect()
                return None

            uid = ':'.join(f'{b:02X}' for b in data)
            atr = toHexString(conn.getATR())

            print("\n" + "="*50)
            print(f"[ACR1281] >>> CARD TAPPED!")
            print(f"  UID: {uid}")
            print(f"  ATR: {atr}") 

            # SCOSTA File read karo
            raw_file = self.read_scosta_file(conn)
            
            parsed, photo_bytes = self.parse_and_extract(raw_file)
        
            # 1. photo_bytes ko Base64 string me badlo
            photo_base64 = None
            if photo_bytes:
                import base64
                photo_base64 = base64.b64encode(photo_bytes).decode('utf-8')
            print("="*50 + "\n")
            card_data = {
                "uid": uid,
                "atr": atr,
                "userdata": parsed,
                "photo_bytes": photo_base64,  
                "photo_size": len(photo_bytes) if photo_bytes else 0
            }

            # State save karo aur connection OPEN rakho
            self.last_uid = uid
            self.last_card = card_data
            self.conn = conn  # Connection open rakha, disconnect nahi kiya!
            return card_data

        except Exception:
            # Card nahi hai (Idle state)
            try: conn.disconnect()
            except: pass
            self.conn = None
            self.last_uid = None
            self.last_card = None
            return None



    

    