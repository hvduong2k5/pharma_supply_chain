# AI-R6: Knowledge Base từ site data và RAG có kiểm soát (#50, #66–#68)

## #66 — DocTypes và sync Item

- `Pharma Knowledge Document`: nguồn (Site Item hoặc Uploaded Document), `source_checksum` SHA-256, `source_modified`, `sync_status` (Pending Sync/Synced/Stale/Error), `access_level` (Internal/Restricted), metadata tải lên (publisher/license), workflow Draft → Chunked → Embedded → Under Review → Approved/Rejected, Retired; `version` tăng mỗi lần nội dung nguồn thay đổi. `track_changes` bật để audit.
- `Pharma Knowledge Chunk`: đoạn nội dung thuộc document (+ `item_code` nguồn), `content_hash`, `access_level`, trạng thái Pending/Embedded/Stale/Error/Retired, `embedding_model`, `embedding_json` (vector trong MariaDB).
- Snapshot Item gồm: tên/mã, hoạt chất phẳng + hoạt chất chuẩn hóa đã duyệt (#55), strength, dosage form, manufacturer, registration number, storage condition, cờ ETC, stock UOM (`knowledge_base.build_item_document_text`).
- Sync idempotent theo checksum: nguồn không đổi giữ nguyên chunk; nguồn đổi thì rebuild chunk, tăng version, document về Chunked/Pending Sync (phải embed + duyệt lại mới truy vấn được). Item disabled/không còn → retire document + chunks.
- Chỉ đồng bộ Item có tồn khả dụng để bán (`available_qty > 0`) trong `Pharmacy Settings.sales_warehouse`; tồn bị giữ chỗ, lô cách ly/hold/recalled/hết hạn và kho bị hạn chế bán không được tính. Khi không còn tồn bán được, tài liệu Item và chunks được retire; khi có tồn trở lại, tài liệu được tạo lại và phải embed/duyệt lại.
- Hook `Item` after_insert/on_update/on_trash enqueue sync sau commit; thay đổi sổ kho, giữ chỗ hoặc lô cũng enqueue đồng bộ sau commit. Quá trình này không làm hỏng lưu chứng từ và bỏ qua install/migrate để import catalog hàng loạt không tạo job theo từng item — dùng `reconcile_knowledge_documents` để bắt kịp.

## #67 — Vector adapter và retrieval

- Abstraction `kb_vector.get_vector_adapter()`: mặc định `MariaDBVectorAdapter` (vector JSON trong MariaDB, cosine ở Python, quét có giới hạn 1000 chunk Embedded); `QdrantVectorAdapter` chỉ dùng khi `kb_vector_backend="qdrant"` và đã cài `qdrant-client` (không có thì fallback MariaDB + warning). Embedder mặc định offline `pharma-hashing-256-v1` (signed token hashing 256 chiều, xác định, không gọi dịch vụ ngoài).
- Index rebuild được hoàn toàn từ MariaDB: `reindex_document` đặt chunk về Pending rồi embed lại từ `content`.
- Retrieval chỉ trả chunk thỏa: `status=Embedded`, document `Approved`, không Stale/Retired, và đạt access filter — `Restricted` chỉ Pharma Pharmacist/System Manager. Desk có nút Test Retrieval trên form Knowledge Document; API `test_knowledge_retrieval(query, limit)`.
- Retrieval kiểm tra tồn bán được hiện thời lần nữa với các tài liệu `Site Item`, nên tài liệu hết tồn không được trả về kể cả khi job đồng bộ nền chưa chạy xong; tài liệu tải lên không bị lọc theo tồn kho.
- Lỗi embed từng chunk được ghi `Error` + `error_log`, không làm hỏng cả document; `retry_failed_chunks` chạy lại các chunk Error/Pending.
- Giới hạn: MariaDB adapter quét tối đa 1000 chunk Embedded (theo creation) — phù hợp pilot; khi vượt ngưỡng cần bật Qdrant. Hashing embedder là baseline offline, chất lượng ngữ nghĩa thấp hơn embedding model thật.

## #68 — Governance tài liệu bổ sung và câu trả lời có citation

- Upload chỉ chấp nhận tệp **private** PDF/TXT/MD (≤10MB, PDF ≤20 trang, kiểm tra magic header PDF, text layer trích bằng pypdf) qua `ingest_uploaded_document`; gắn File vào document bằng cơ chế private-file binding sẵn có.
- Workflow duyệt ở controller DocType: chuyển Approved/Rejected bắt buộc role Pharmacist/System Manager + review notes; duyệt tài liệu tải lên bắt buộc có publisher + license. Nội dung tải lên đã Approved là bất biến (muốn sửa phải Retire và tạo version mới). Site Item document đã duyệt bị đổi nguồn sẽ về Chunked chờ duyệt lại.
- `answer_with_citations(question)`: chỉ dùng chunk đã retrieval (extractive, không gọi LLM ngoài); không đạt ngưỡng hỗ trợ thì trả `supported=false`, `answer=null`, `citations=[]` kèm thông báo không có tài liệu — không bịa nguồn. Khi có hỗ trợ, mỗi citation gồm document/title/chunk/chunk_index/item_code/version/SHA-256.
- Golden evaluation: `run_evaluation` sync+embed+approve các Item fixture rồi đo RAG top-1 trên 2 case mẫu (ngưỡng 100%); harness không truyền `rag_fn` thì vẫn báo cáo `unsupported` trung thực.

## Vận hành

```bash
bench --site pharma.localhost migrate
bench --site pharma.localhost execute pharma_supply_chain.knowledge_base.reconcile_knowledge_documents --kwargs "{'limit': 200}"
bench --site pharma.localhost execute pharma_supply_chain.knowledge_base.approve_site_documents --kwargs "{'limit': 200}"
bench --site pharma.localhost execute pharma_supply_chain.knowledge_base.retry_failed_chunks
bench --site pharma.localhost run-tests --module pharma_supply_chain.tests.test_knowledge_base
```

Retention: document Retired giữ lại chunks Retired để truy vết (không xóa cứng); quy trình xóa ảnh/tệp nguồn vẫn theo retention của phiên quét (#71), tài liệu KB tải lên giữ theo vòng đời document.
