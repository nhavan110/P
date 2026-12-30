# Quy chuẩn tạo `data/company_ai.json`

Giữ nguyên cấu trúc JSON và frontend. Không đưa khuyến nghị mua/bán, không thêm mục định giá, so đối thủ hay trung bình ngành.

## Trường bắt buộc mỗi mã
`name, sector, type, tagline, overall, summary, overview{position, latest_period, latest_as_of, latest_items}, business{overview, segments[{name, role, detail}], moat}, financials{scores, strengths, weaknesses}, story{narrative, drivers, risks}, updated_at`

- `overall`, `rating`: Tốt / Ổn / Cảnh báo.
- `strengths`, `weaknesses`: 3–5 ý, tổng hợp, không chép lại `scores`.

## `financials.scores`: đúng 7 nhóm, đúng thứ tự
Mỗi nhóm có `group, rating, comment` (1–2 câu: nhận định + nguyên nhân), `evidence` (số, kỳ, đơn vị).

1. `ROE`: ROE, ROA, xu hướng; ROE cao nhờ đòn bẩy thì không tự coi là tốt.
2. `Tăng trưởng`: tăng bao nhiêu (doanh thu, LNST, EPS, CAGR, kỳ mới nhất).
3. `Chất lượng tăng trưởng`: tăng từ đâu và có bền không (cốt lõi hay bất thường; sản lượng, giá, biên, chi phí; dòng tiền; mức tập trung). Không lặp nhóm 2.
4. `Biên lợi nhuận`: gộp, hoạt động, ròng, nguyên nhân.
5. `Đòn bẩy & lãi vay`: D/E, cơ cấu nợ, khả năng trả lãi.
6. `Chi phí`: bán hàng, quản lý, hiệu quả theo quy mô.
7. `Vốn lưu động & dòng tiền`: CFO, Capex, FCF, tồn kho, phải thu; tách FCF âm do đầu tư với do kinh doanh yếu.

## Kiểm tra trước khi ghi
- Lợi nhuận tăng đột biến một quý: tìm thuyết minh/tin về khoản một lần (chuyển nhượng, miễn lãi, đánh giá lại). Nếu có, nêu số tiền, nguồn và mức tăng sau khi loại; sửa cả `tagline`, `summary`, nhận xét `Tăng trưởng`.
- Nền cùng kỳ thấp hoặc âm: nói rõ.
- So cùng phạm vi: LNST toàn công ty với kế hoạch LNST toàn công ty; lãi cổ đông mẹ với phần cổ đông mẹ.
- Ngân hàng, chứng khoán: dùng chỉ tiêu đặc thù, không chấm CFO như doanh nghiệp sản xuất.
- Tách số thực tế với dự phóng (ghi rõ nguồn/giả định). Không tự tạo số.
