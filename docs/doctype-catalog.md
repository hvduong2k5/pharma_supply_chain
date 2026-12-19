# Catalog DocType — `pharma_supply_chain` va cac DocType ERPNext loi

> Du lieu thu thap truc tiep tu DB site `pharma.localhost` (apps: frappe, payments, erpnext, pharma_supply_chain). Dem `tabDocType` = 896, trong do co du lieu that = 255. Trang `/desk/build/doctype` hien tat ca DocType ke thua tu moi app cai dat, nen nhin rat nhieu - day la ly do.

## 1. DocType cua rieng app (18)

### Drug Recall
- **Vai tro:** Phieu thu hoi lo thuoc (quyet dinh thu hoi hang loat theo lo).
- **Quyen (roles):** Stock Manager, System Manager
- **Trang thai tren demo:** Trang thai thu hoi theo lo; khong can du lieu hien tai (0 ban ghi tren demo).

### Drug Recall Batch (child)
- **Vai tro:** Dong con cua Drug Recall: moi dong la 1 cap (Item, Batch) bi thu hoi.
- **Quyen (roles):** Theo parent
- **Trang thai tren demo:** Chi ton tai ben trong Drug Recall.

### Pharma Active Ingredient
- **Vai tro:** Tu dien chuan hoa hoat chat: ten chuan, normalized name/key, dong nghia (synonyms), trang thai duyet. Day la nguon Dri cua toan bo engine tuong tac.
- **Quyen (roles):** Pharma Pharmacist, Stock User, System Manager
- **Trang thai tren demo:** 1.568 ban ghi - da chuan hoa tu catalog 54k.

### Pharma Batch Release
- **Vai tro:** Lenh xuat/thu hoi hang chuan: xuat kho cach ly -> kho ban sau QC, kem so luong va ghi chu kiem dinh.
- **Quyen (roles):** Stock Manager, System Manager
- **Trang thai tren demo:** 4 ban ghi.

### Pharma Catalog Import
- **Vai tro:** Phien import danh muc: theo doi file nguon, checksum, phien ban parser, tong dong/cho duyet/bi tu choi + bao cao.
- **Quyen (roles):** Pharma Pharmacist, System Manager
- **Trang thai tren demo:** 1 phien - nguon du lieu 54.540 dong tu ds-thuoc.xlsx.

### Pharma Interaction Evidence
- **Vai tro:** Bang chung: trich dan, nguon, phien ban, URL, ngay xuat ban, doan trich - moi Rule phai co it nhat 1 Evidence da duyet.
- **Quyen (roles):** Pharma Pharmacist, System Manager
- **Trang thai tren demo:** 390 ban ghi (tu bang 3.1 MOH PDF, dang Draft).

### Pharma Interaction Finding
- **Vai tro:** Ket qua danh gia tuong tac cho 1 phien quet: cap hoat chat, muc do, khuyen nghi, nguon/bang chung, trang thai xu ly (Open/Acknowledged/Escalated/Resolved), nguoi ky nhan/giai quyet.
- **Quyen (roles):** Pharma Pharmacist, Sales User, System Manager
- **Trang thai tren demo:** 0 ban ghi - chua co phien quet nao phat sinh finding tren demo.

### Pharma Interaction Rule
- **Vai tro:** Quy tac tuong tac: cap hoat chat A-B, muc do (Minor/Moderate/Major/Contraindicated), khuyen nghi, hieu luc (from/to), nguon + bang chung kem theo. Chi rule Approved + con hieu luc moi duoc engine dung.
- **Quyen (roles):** Pharma Pharmacist, System Manager
- **Trang thai tren demo:** 390 ban ghi (Draft tu ETL MOH).

### Pharma Item Ingredient (child)
- **Vai tro:** Thanh phan chuan hoa gan vao Item: hoat chat, ham luong, dang bao che, duong dung, trang thai duyet.
- **Quyen (roles):** Theo parent (Item)
- **Trang thai tren demo:** 7.784 dong da gan.

### Pharma Knowledge Chunk (RAG)
- **Vai tro:** Doan van da chia nho cua tai lieu tri thuc, kem embedding (phong ban tuong minh) + muc truy cap. Day la don vi truy van cua RAG.
- **Quyen (roles):** Pharma Pharmacist, Sales Manager, Sales User, System Manager
- **Trang thai tren demo:** 0 ban ghi tren demo (chua sync chunk).

### Pharma Knowledge Document (RAG)
- **Vai tro:** Tai lieu tri thuc: snapshot Item tu site hoac file tai len, checksum, phien ban, trang thai duyet, muc truy cap (Internal/Restricted).
- **Quyen (roles):** Pharma Pharmacist, Sales Manager, Sales User, System Manager
- **Trang thai tren demo:** 0 ban ghi tren demo.

### Pharma Mapping Review
- **Vai tro:** Hang doi duyet mapping: dong catalog tho -> ung vien tach thanh phan -> duoc si xac nhan -> gan vao Item. Sua chua mapping sai la noi lam viec chinh giai doan trien khai.
- **Quyen (roles):** Pharma Pharmacist, System Manager
- **Trang thai tren demo:** 4.500 hang doi duyet (1.592 da chap nhan).

### Pharma Rule Evidence (child)
- **Vai tro:** Dong con noi Rule -> Evidence (nhieu-nhieu).
- **Quyen (roles):** Theo parent (Rule)
- **Trang thai tren demo:** 390 dong.

### Pharmacy Settings (Single)
- **Vai tro:** Cau hinh he thong 1 ban ghi duy nhat: 3 kho (cach ly/ban/return), nguong canh bao het han, cac co chan tuong tac, retention don.
- **Quyen (roles):** Stock Manager, System Manager
- **Trang thai tren demo:** 13 gia tri da set.

### Prescription
- **Vai tro:** Don thuoc chinh thuc: benh nhan, khach hang, bac si ke don, tep don kem, trang thai (Pending/Verified...), dau vet xaac minh va cac ly do tu choi/huy/ban mot phan.
- **Quyen (roles):** Pharma Pharmacist, Sales Manager, Sales Master Manager, Sales User, System Manager
- **Trang thai tren demo:** 0 ban ghi tren demo (don quet da tao nhung chua phat sinh Prescription).

### Prescription Item (child)
- **Vai tro:** Dong thuoc trong Prescription: ma hang, so luong, UOM, huong dan + vet truy nguon goc tu phien quet (thuoc tren don -> thuoc cap phat nao, ai quyet dinh, ly do thay thuoc).
- **Quyen (roles):** Theo parent (Prescription)
- **Trang thai tren demo:** 0 dong (theo Prescription).

### Prescription Scan
- **Vai tro:** Phien quet don AI (R3): workflow 10 trang thai, ket qua OCR bat bien, ten benh nhan OCR kem do tin cay/trang/bbox, audit review, danh gia tuong tac, tom tat AI co trich dan, lien ket Prescription va Sales Invoice da tao.
- **Quyen (roles):** Pharma Pharmacist, Sales Manager, Sales Master Manager, Sales User, System Manager
- **Trang thai tren demo:** 9 phien tren demo (mock + that).

### Prescription Scan Item (child)
- **Vai tro:** Dong thuoc trong phien quet: ten OCR, lieu dung, so luong, do tin cay tung truong, bbox, thuoc khop dang cap phat, tinh trang ton/thieu, lo FEFO goi y, serial, co ETC.
- **Quyen (roles):** Theo parent (Prescription Scan)
- **Trang thai tren demo:** 21 dong.

## 2. DocType ERPNext loi dang dung that (20)

### Item
- **Vai tro:** Danh muc hang hoa/thuoc (ma, ten, nhom, UOM, theo lo/serial, hang ton hay khong). Doi tuong trung tam - moi ban hang/tuong tac đều quy ve day.
- **Quyen (roles):** System Manager (quan tri danh muc)
- **Trang thai tren demo:** 54.545 Item (54.540 catalog + 5 demo).

### Item Group
- **Vai tro:** Nhom phan cap danh muc (cay phan cap).
- **Quyen (roles):** Item Manager / System Manager
- **Trang thai tren demo:** 17 nhom.

### Warehouse
- **Vai tro:** Kho theo cay. App nay phan biet 3 vai tro: kho cach ly (QC), kho ban, kho tra hang - phan biet bang cau hinh Pharmacy Settings + co Restricted for Sale.
- **Quyen (roles):** Stock Manager/User
- **Trang thai tren demo:** 13 kho.

### Batch
- **Vai tro:** Lo hang: so lo, han dung, trang thai chat luong. App Pharma chen them nguon goc Chat luong (Quarantine/Released/Hold/Recalled) de chan ban lo loi.
- **Quyen (roles):** Stock roles
- **Trang thai tren demo:** 6 lo.

### Serial No
- **Vai tro:** So serial cho thiet bi/thuoc quan ly theo serial.
- **Quyen (roles):** Stock roles
- **Trang thai tren demo:** 2 serial.

### Stock Ledger Entry
- **Vai tro:** So cai tong hop ton: moi bien dong ton ghi 1 dong (nhap/xuat, kho, lo, gia von). Nguon su that cho ton kho.
- **Quyen (roles):** He thong
- **Trang thai tren demo:** 20 dong tren demo.

### Bin
- **Vai tro:** Ton kho hien tai theo (Item, Warehouse): ton thuc te, giu cho, ton du kien. Doc nhanh, khong phai so cai chinh thuc.
- **Quyen (roles):** He thong
- **Trang thai tren demo:** 10 dong.

### Stock Entry
- **Vai tro:** Phieu kho noi bo: nhap kho, xuat kho, chuyen kho, kiem ke. Cac thao tac QC release/chuyen kho ban deu qua day.
- **Quyen (roles):** Stock roles
- **Trang thai tren demo:** 5 phieu.

### Company
- **Vai tro:** Phap nhan/phong ban ke toan - rang buoc moi chung tu kho/ban.
- **Quyen (roles):** System Manager
- **Trang thai tren demo:** 2 cong ty tren demo.

### Customer
- **Vai tro:** Khach hang mua thuoc (ca nhan/cong ty) - lien ket voi Prescription va Sales Invoice.
- **Quyen (roles):** Sales roles
- **Trang thai tren demo:** 3 khach.

### Supplier
- **Vai tro:** Nha cung cap - lien ket Purchase Receipt/Order.
- **Quyen (roles):** Purchase roles
- **Trang thai tren demo:** 2 nha.

### Sales Invoice
- **Vai tro:** Hoa don ban hang: ban le/POS, tru kho khi submit, tinh tien/thue. App Pharma chen them lien ket Prescription da xac minh + ly do ban mot phan.
- **Quyen (roles):** Sales roles
- **Trang thai tren demo:** 0 tren demo.

### POS Invoice
- **Vai tro:** Hoa don tai quay POS. Cung duoc gan co Prescription nhu Sales Invoice.
- **Quyen (roles):** POS User
- **Trang thai tren demo:** 0 tren demo.

### Payment Entry
- **Vai tro:** Thu/chi tien, doi soat cong no.
- **Quyen (roles):** Accounts roles
- **Trang thai tren demo:** 0 tren demo.

### Purchase Order / Purchase Receipt / Purchase Invoice
- **Vai tro:** Chuoi mua hang: dat hang -> nhap hang (thuong vao kho cach ly) -> hoa don mua. Nhap kho Pharma luon di qua QC truoc khi ban duoc.
- **Quyen (roles):** Purchase roles
- **Trang thai tren demo:** 1/2/0 tren demo.

### Delivery Note
- **Vai tro:** Phieu giao hang tu don ban (xuat kho giao khach).
- **Quyen (roles):** Stock/Sales roles
- **Trang thai tren demo:** 0 tran demo.

### UOM
- **Vai tro:** Don vi tinh (Vien, Hop, Chai...). Item quy doi ve UOM chuan qua UOM Conversion Detail.
- **Quyen (roles):** Item roles
- **Trang thai tren demo:** 255 don vi.

### Item Price / Price List
- **Vai tro:** Bang gia ban. Item chi ban duoc neu co gia trong Price List dang dung.
- **Quyen (roles):** Sales/Accounts roles
- **Trang thai tren demo:** 10 gia / 2 bang.

### Territory
- **Vai tro:** Phan cap dia ban ban hang (dung cho bao cao doanh so theo khu vuc).
- **Quyen (roles):** System Manager
- **Trang thai tren demo:** 3 dia ban.

### User / Role
- **Vai tro:** Tai khoan va quyen. Role noi tieng: System Manager (quan tri), Pharma Pharmacist (duoc si), Stock User/Manager (thu kho/quan ly kho).
- **Quyen (roles):** System Manager
- **Trang thai tren demo:** 6 user / 51 role.

## 3. Phan custom len DocType goc

Khong co DocType nao bi custom truc tiep qua UI (`tabDocType.custom=1` bang 0). Phan minh custom nam o 3 lop:

### 3.1 Custom Field (18 truong pharma_*)

| DocType goc | Truong chen them |
|---|---|
| `Item` | `pharma_active_ingredient`, `pharma_strength`, `pharma_dosage_form`, `pharma_route`, `pharma_is_prescription_drug` (ETC), `pharma_manufacturer_name`, `pharma_registration_number`, `pharma_storage_condition`, `pharma_ingredients` (bang Child Table thanh phan chuan hoa) |
| `Batch` | `pharma_quality_status`, `pharma_hold_reason`, `pharma_approved_by`, `pharma_approved_on` |
| `Warehouse` | `pharma_is_restricted_for_sale` |
| `Sales Invoice` | `pharma_prescription`, `pharma_partial_sale_reason` |
| `POS Invoice` | `pharma_prescription`, `pharma_partial_sale_reason` |

### 3.2 Logic gan vao DocType ERPNext qua `hooks.py` (doc_events)

- `Item` / `Batch` / `Stock Ledger Entry` / `Stock Reservation Entry`: tu dong dong bo Knowledge Base khi ton/chang thai thay doi.
- `Sales Invoice` / `POS Invoice` (validate + before_submit) va `Delivery Note` / `Purchase Receipt`: ep kiem tra chat luong lo, chan ban thuoc ETC khi chua co Prescription da xac minh hoac don quet chua san sang (`selling_guard`), chan ban khi co finding tuong tac Contraindicated chua xu ly.
- `Stock Entry` before_submit: chan chuyen kho cac lo chua qua QC.
- `Serial and Batch Bundle`: chan bundle sai lo/serial/het han.

### 3.3 Phan con lai tren DB (ke thua ERPNext, khong phai minh sua)

- Tong Custom Field: 40 (18 truong Pharma + 22 tu ERPNext/Payments).
- Property Setter: 189 (dean mac dinh ERPNext nhu an `in_words`/`rounded_total`...).
- Custom DocPerm: 150 tren 14 DocType - phan lon ke thua ERPNext; nhom `Batch`/`Serial and Batch Bundle`/`Prescription` la do app siet quyen theo role.

## 4. Toan bo 896 DocType theo module (ke thua, chi so luong)

| Module | Tong | Co du lieu |
|---|---:|---:|
| Accounts | 191 | 36 |
| Core | 108 | 54 |
| Stock | 77 | 26 |
| Desk | 69 | 39 |
| Manufacturing | 50 | 4 |
| Setup | 40 | 14 |
| Website | 39 | 12 |
| CRM | 28 | 5 |
| Assets | 26 | 0 |
| Integrations | 24 | 6 |
| Flow | 20 | 4 |
| Selling | 20 | 5 |
| Buying | 20 | 6 |
| **Pharma Supply Chain** | **18** | **11** |
| Email | 17 | 4 |
| Automation | 16 | 1 |
| Quality Management | 16 | 0 |
| Projects | 15 | 3 |
| Subcontracting | 13 | 0 |
| Support | 11 | 2 |
| Payment Gateways | 9 | 4 |
| Workflow | 9 | 2 |
| Printing | 8 | 5 |
| Studio | 7 | 0 |
| Custom | 7 | 2 |
| Contacts | 7 | 5 |
| Telephony / Regional / Maintenance / Utilities / EDI / Bulk Transaction / Communication / Portal / Geo | 31 | 9 |

## 5. Ghi chu ve cac DocType chua dung tren demo

7 DocType Pharma da co schema + logic nhung chua co du lieu (Drug Recall, Knowledge Document/Chunk, Interaction Finding, Prescription + Item) la cac tinh nang da xong code nhung chua phat sinh du lieu that tren site demo - khong phai code thieu. Khi co mapping hoat chat duyet day du va phien quet/duoc si dung that, cac DocType nay se co du lieu.

Cac module ERPNext nhu Manufacturing, Assets, Subcontracting, Projects la tinh nang ke thua gan san - neu nha thuoc khong dung thi cu de nguyen, khong anh huong van hanh (chi ton dung luong phan nao).
