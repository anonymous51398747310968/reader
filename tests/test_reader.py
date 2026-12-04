"""Run with python -m unittest discover -s tests after installing Playwright and Chromium."""

import os
import unittest
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from playwright.sync_api import expect, sync_playwright


class ReaderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[1]
        handler = partial(SimpleHTTPRequestHandler, directory=str(root))
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        cls.addClassCleanup(server.server_close)
        Thread(target=server.serve_forever, daemon=True).start()
        cls.addClassCleanup(server.shutdown)
        cls.url = f"http://127.0.0.1:{server.server_port}/"

        playwright = sync_playwright().start()
        cls.addClassCleanup(playwright.stop)
        cls.browser = playwright.chromium.launch(
            executable_path=os.environ.get("CHROMIUM_PATH")
        )
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.context = self.browser.new_context(
            has_touch=True, viewport={"width": 390, "height": 844}
        )
        self.addCleanup(self.context.close)
        self.page = self.context.new_page()
        self.page.goto(self.url)
        with self.page.expect_file_chooser() as chooser:
            self.page.locator("#addBtn").tap()
        text = "# 冒頭\n\n" + ("本文を読む。" * 30 + "\n\n") * 80 + "# 結末"
        chooser.value.set_files(
            {"name": "長編.md", "mimeType": "text/markdown", "buffer": text.encode()}
        )
        expect(self.page.locator(".book-title")).to_have_text("長編")

    def swipe_row(self, dx, dy=0):
        box = self.page.locator(".book").first.bounding_box()
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        self.swipe(x, y, dx, dy)

    def swipe(self, x, y, dx, dy=0):
        session = self.context.new_cdp_session(self.page)

        def touch(kind, points):
            session.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": points})

        touch("touchStart", [{"x": x, "y": y}])
        for step in range(1, 7):
            touch("touchMove", [{"x": x + dx * step / 6, "y": y + dy * step / 6}])
        touch("touchEnd", [])
        session.detach()

    def test_vertical_drag_and_reverse_swipe(self):
        remove = self.page.get_by_role("button", name="長編を削除")
        self.swipe_row(3, -90)
        expect(self.page.locator(".book-del")).not_to_be_in_viewport(ratio=0.01)
        expect(self.page.locator("#reader")).to_be_hidden()
        self.swipe_row(-120)
        expect(remove).to_be_in_viewport(ratio=0.95)
        self.swipe_row(120)
        expect(self.page.locator(".book-del")).not_to_be_in_viewport(ratio=0.01)
        self.page.locator(".book-open").tap()
        expect(self.page.locator("#reader")).to_be_visible()

    def test_scroll_a_long_shelf(self):
        page = self.page
        with page.expect_file_chooser() as chooser:
            page.locator("#addBtn").tap()
        chooser.value.set_files([
            {"name": f"本{i}.txt", "mimeType": "text/plain", "buffer": b"text"}
            for i in range(16)
        ])
        expect(page.locator(".book")).to_have_count(17)
        self.swipe_row(4, -120)
        page.wait_for_function("window.scrollY > 0")
        expect(page.locator(".book.swiped")).to_have_count(0)
        expect(page.locator("#reader")).to_be_hidden()

    def test_delete_while_another_tab_is_reading(self):
        reader = self.context.new_page()
        reader.goto(self.url)
        reader.locator(".book-open").tap()
        self.page.bring_to_front()

        remove = self.page.get_by_role("button", name="長編を削除", exact=True)
        expect(self.page.locator(".book-del")).not_to_be_in_viewport(ratio=0.01)
        self.swipe_row(-120)
        remove.tap()
        self.page.locator("#cancelDialog").tap()
        expect(self.page.locator(".book-open")).to_have_count(1)
        expect(self.page.locator(".book-del")).not_to_be_in_viewport(ratio=0.01)
        self.swipe_row(-120)
        remove.tap()
        self.page.locator("#saveDialog").tap()
        expect(self.page.locator(".book-open")).to_have_count(0)

        reader.locator("#backBtn").tap()
        expect(reader.locator("#empty")).to_be_visible()
        self.page.reload()
        expect(self.page.locator("#shelf")).not_to_have_attribute("inert", "")
        expect(self.page.locator(".book-open")).to_have_count(0)

    def test_switch_writing_direction_keeps_position(self):
        page = self.page
        page.locator(".book-open").tap()
        page.locator("#progSlider").fill("440")
        for direction in ("縦書き", "横書き", "縦書き"):
            page.locator("#setBtn").tap()
            page.get_by_role("button", name=direction, exact=True).tap()
            page.locator("#sheetBack").tap(position={"x": 5, "y": 5})
            expect(page.locator("#progPct")).to_have_text("44%")

        for value, heading in [("0", "冒頭"), ("1000", "結末")]:
            page.locator("#progSlider").fill(value)
            expect(page.get_by_role("heading", name=heading)).to_be_in_viewport()

    def test_contents_drawer_jumps_in_both_directions(self):
        page = self.page
        page.locator(".book-open").tap()
        drawer = page.get_by_role("dialog", name="目次")
        for direction in ("横書き", "縦書き"):
            page.locator("#setBtn").tap()
            page.get_by_role("button", name=direction, exact=True).tap()
            page.locator("#sheetBack").tap(position={"x": 5, "y": 5})
            self.swipe(16, 400, 120)
            expect(drawer).to_be_visible()
            drawer.get_by_role("button", name="結末").tap()
            expect(drawer).to_be_hidden()
            expect(page.get_by_role("heading", name="結末")).to_be_in_viewport()
            page.get_by_role("button", name="目次").tap()
            drawer.get_by_role("button", name="冒頭").tap()
            expect(page.get_by_role("heading", name="冒頭")).to_be_in_viewport()

    def test_contents_tracks_each_books_headings(self):
        page = self.page
        filler = ("長い段落。" * 40 + "\n\n") * 30
        text = "## 同名\n\n" + filler + "###### **同名**\n\n" + filler
        with page.expect_file_chooser() as chooser:
            page.locator("#addBtn").tap()
        chooser.value.set_files([
            {"name": "章立て.md", "mimeType": "text/markdown", "buffer": text.encode()},
            {"name": "短文.txt", "mimeType": "text/plain", "buffer": "本文".encode()},
        ])
        page.get_by_role("button", name="章立て 0%").tap()
        page.locator("#contentsBtn").tap()
        panel = page.locator("#contentsPanel")
        entries = panel.get_by_role("button", name="同名", exact=True)
        expect(entries).to_have_count(2)
        entries.nth(1).tap()
        expect(page.get_by_role("heading", name="同名", level=6)).to_be_in_viewport()
        page.locator("#backBtn").tap()
        page.get_by_role("button", name="短文 0%").tap()
        page.locator("#contentsBtn").tap()
        expect(panel.get_by_text("この本には見出しがありません。")).to_be_visible()
        expect(entries).to_have_count(0)
        self.swipe(180, 250, -120)
        expect(panel).to_be_hidden()

    def test_contents_scrolls_to_the_section_being_read(self):
        page = self.page
        paragraph = "物語が続く。" * 90
        # Identical titles ensure the drawer uses document position to select the entry.
        text = ("## 同じ見出し\n\n" + paragraph + "\n\n" + paragraph + "\n\n") * 48
        with page.expect_file_chooser() as chooser:
            page.locator("#addBtn").tap()
        chooser.value.set_files(
            {"name": "長い目次.md", "mimeType": "text/markdown", "buffer": text.encode()}
        )
        page.get_by_role("button", name="長い目次 0%").tap()
        panel = page.locator("#contentsList")
        reader = page.locator("#readerScroll")
        for direction in ("横書き", "縦書き"):
            page.locator("#setBtn").tap()
            page.get_by_role("button", name=direction, exact=True).tap()
            page.locator("#sheetBack").tap(position={"x": 5, "y": 5})
            for chapter in (33, 10):
                page.locator("#readerContent p").nth(2 * chapter + 1).evaluate(
                    "p => p.scrollIntoView({block:'start'})"
                )
                position = reader.evaluate("r => [r.scrollLeft, r.scrollTop]")
                if chapter == 33:
                    self.swipe(16, 400, 120)
                else:
                    page.locator("#contentsBtn").tap()
                entry = panel.get_by_role("button").nth(chapter)
                expect(entry).to_be_in_viewport(ratio=1)
                expect(entry).to_have_attribute("aria-current", "location")
                self.assertEqual(reader.evaluate("r => [r.scrollLeft, r.scrollTop]"), position)
                page.locator("#closeContents").tap()

    def hold_book(self, title):
        row = self.page.locator(".book-open").filter(has_text=title)
        box = row.bounding_box()
        point = {"x": box["x"] + 45, "y": box["y"] + box["height"] / 2}
        session = self.context.new_cdp_session(self.page)
        try:
            session.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [point]})
            expect(row).to_have_attribute("aria-pressed", "true", timeout=2000)
        finally:
            session.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
            session.detach()
        expect(row).to_have_attribute("aria-pressed", "true")

    def test_bulk_delete_respects_selection_and_folder(self):
        page = self.page
        page.locator(".folder-new").tap()
        page.get_by_role("textbox", name="フォルダ名").fill("小説")
        page.locator("#saveDialog").tap()
        expect(page.locator("#collectionName")).to_contain_text("小説")
        with page.expect_file_chooser() as chooser:
            page.locator("#addBtn").tap()
        chooser.value.set_files([
            {"name": f"短編{i}.md", "mimeType": "text/markdown", "buffer": b"text"}
            for i in range(3)
        ])
        expect(page.locator(".book")).to_have_count(3)
        expect(page.get_by_role("button", name="複数選択")).to_have_count(0)
        self.hold_book("短編0")
        expect(page.get_by_role("dialog")).to_have_count(0)
        page.get_by_role("button", name="すべて選択").tap()
        expect(page.get_by_role("button", name="3冊を削除")).to_be_visible()
        page.get_by_role("button", name="キャンセル").tap()
        expect(page.locator(".book-open[aria-pressed]")).to_have_count(0)
        self.hold_book("短編0")
        page.locator(".book-open").filter(has_text="短編2").tap()
        page.get_by_role("button", name="2冊を削除").tap()
        expect(page.locator(".book-title")).to_have_text(["短編1"])
        expect(page.locator(".folder-card small")).to_have_text("1冊")
        page.locator("#allTab").tap()
        expect(page.locator(".book-title")).to_have_count(2)
        page.reload()
        expect(page.locator(".book-title")).to_have_text(["短編1", "長編"])

    def test_bulk_delete_all_in_memory(self):
        page = self.page
        page.add_init_script("Object.defineProperty(window, 'indexedDB', { value: undefined })")
        page.reload()
        expect(page.locator("#memWarn")).to_be_visible()
        with page.expect_file_chooser() as chooser:
            page.locator("#addBtn").tap()
        chooser.value.set_files([
            {"name": name, "mimeType": "text/plain", "buffer": b"text"}
            for name in ("一.txt", "二.txt")
        ])
        page.get_by_role("button", name="一の操作").tap()
        page.get_by_role("button", name="複数選択").tap()
        expect(page.get_by_role("dialog")).to_have_count(0)
        page.get_by_role("button", name="すべて選択").tap()
        page.get_by_role("button", name="2冊を削除").tap()
        expect(page.locator("#empty")).to_be_visible()
        expect(page.locator("#bookCount")).to_have_text("(0)")

    def test_paragraph_indent_preserves_leading_spaces(self):
        page = self.page
        text = "地の文\n\n　全角\n\n  **半角**\n\n>　引用\n\n> 引用"
        with page.expect_file_chooser() as chooser:
            page.locator("#addBtn").tap()
        chooser.value.set_files(
            {"name": "字下げ.md", "mimeType": "text/markdown", "buffer": text.encode()}
        )
        page.locator(".book-open").filter(has_text="字下げ").tap()
        paragraphs = page.locator("#readerContent p")
        expect(paragraphs).to_have_count(5)
        for direction in ("横書き", "縦書き"):
            page.locator("#setBtn").tap()
            page.get_by_role("button", name=direction, exact=True).tap()
            for setting in ("一字下げ", "なし"):
                page.locator("#indentSeg").get_by_role("button", name=setting).tap()
                auto = paragraphs.first.evaluate("p => getComputedStyle(p).fontSize") if setting == "一字下げ" else "0px"
                actual = paragraphs.evaluate_all("ps => ps.map(p => getComputedStyle(p).textIndent)")
                self.assertEqual(actual, [auto, "0px", "0px", "0px", auto])
                for index, spaces in [(1, "　"), (2, "  "), (3, "　")]:
                    paragraph = paragraphs.nth(index)
                    self.assertTrue(paragraph.text_content().startswith(spaces))
                    advance = paragraph.evaluate("""(p, n) => {
                        const text = document.createTreeWalker(p, NodeFilter.SHOW_TEXT).nextNode();
                        const range = document.createRange();
                        range.setStart(text, 0); range.setEnd(text, n);
                        const rect = range.getBoundingClientRect();
                        return getComputedStyle(p).writingMode === "vertical-rl" ? rect.height : rect.width;
                    }""", len(spaces))
                    self.assertGreater(advance, 0)
            page.locator("#sheetBack").tap(position={"x": 5, "y": 5})

    def test_move_selected_books_to_new_and_existing_folders(self):
        page = self.page
        with page.expect_file_chooser() as chooser:
            page.locator("#addBtn").tap()
        chooser.value.set_files(
            {"name": "短編.txt", "mimeType": "text/plain", "buffer": b"text"}
        )
        expect(page.locator(".book-title")).to_have_count(2)
        page.locator(".folder-new").tap()
        page.get_by_role("textbox", name="フォルダ名").fill("既読")
        page.locator("#saveDialog").tap()
        expect(page.locator("#collectionName")).to_contain_text("既読")
        page.locator("#allTab").tap()
        self.hold_book("長編")
        page.locator(".book-open").filter(has_text="短編").tap()
        page.get_by_role("button", name="移動", exact=True).tap()
        picker = page.get_by_role("region", name="2冊の移動先")
        expect(picker).to_be_visible()
        picker.get_by_role("button", name="戻る").tap()
        expect(page.locator(".book-open[aria-pressed=true]")).to_have_count(2)
        page.get_by_role("button", name="移動", exact=True).tap()
        picker.get_by_role("button", name="新しいフォルダ").tap()
        picker.get_by_role("textbox", name="フォルダ名").fill("既読")
        picker.get_by_role("button", name="作成して移動").tap()
        expect(picker.get_by_role("alert")).to_have_text("同じ名前のフォルダがあります。")
        picker.get_by_role("textbox", name="フォルダ名").fill("未読")
        picker.get_by_role("button", name="作成して移動").tap()
        expect(page.locator("#collectionName")).to_have_text("未読（2冊）")
        self.hold_book("短編")
        page.get_by_role("button", name="移動", exact=True).tap()
        picker = page.get_by_role("region", name="1冊の移動先")
        expect(picker.get_by_role("button", name="未読", exact=True)).to_be_disabled()
        picker.get_by_role("button", name="既読", exact=True).tap()
        expect(page.locator("#collectionName")).to_have_text("既読（1冊）")
        expect(page.locator(".book-title")).to_have_text(["短編"])
        page.reload()
        page.locator(".folder-card").filter(has_text="未読").tap()
        expect(page.locator(".book-title")).to_have_text(["長編"])

    def test_collect_books_on_the_shelf_and_unfile(self):
        page = self.page
        page.locator(".folder-new").tap()
        page.get_by_role("textbox", name="フォルダ名").fill("作品集")
        page.locator("#saveDialog").tap()
        add = page.get_by_role("button", name="本を選んで追加")
        add.tap()
        expect(page.get_by_role("dialog")).to_have_count(0)
        action = page.get_by_role("button", name="0冊を移動")
        expect(action).to_be_disabled()
        page.locator(".book-open").tap()
        page.get_by_role("button", name="キャンセル").tap()
        expect(page.locator("#folderEmpty")).to_be_visible()
        add.tap()
        page.locator(".book-open").tap()
        page.get_by_role("button", name="1冊を移動").tap()
        expect(page.locator("#collectionName")).to_have_text("作品集（1冊）")
        expect(add).to_be_disabled()
        page.locator("#allTab").tap()
        expect(page.locator(".book-folder")).to_have_text("作品集")
        page.get_by_role("button", name="長編の操作").tap()
        page.get_by_role("button", name="フォルダに移動").tap()
        page.locator("#moveChoices").get_by_role("button", name="未分類").tap()
        expect(page.locator("#movePanel")).to_be_hidden()
        expect(page.locator(".book-title")).to_have_text("長編")
        expect(page.locator(".book-folder")).to_have_count(0)
        page.locator("#folderTab").tap()
        page.locator(".folder-card").filter(has_text="作品集").tap()
        expect(page.locator("#folderEmpty")).to_be_visible()

    def test_shelf_stays_visible_and_switches_folders_in_place(self):
        page = self.page
        rack = page.locator("#folderRack")
        for title in ("読みかけ", "読了"):
            page.locator(".folder-new").tap()
            page.get_by_role("textbox", name="フォルダ名").fill(title)
            page.locator("#saveDialog").tap()
            expect(page.locator("#collectionName")).to_contain_text(title)
            expect(rack).to_be_visible()
        with page.expect_file_chooser() as chooser:
            page.locator("#addBtn").tap()
        chooser.value.set_files({"name": "掌編.txt", "mimeType": "text/plain", "buffer": b"text"})
        expect(page.locator(".book-title")).to_have_text("掌編")
        first = rack.get_by_role("button", name="読みかけ 0冊")
        second = rack.get_by_role("button", name="読了 1冊")
        first.tap()
        expect(first).to_have_attribute("aria-pressed", "true")
        expect(second).to_have_attribute("aria-pressed", "false")
        expect(page.locator("#folderEmpty")).to_be_visible()
        second.tap()
        expect(second).to_be_focused()
        expect(page.locator(".book-title")).to_have_text("掌編")
        expect(rack).to_be_in_viewport()
        second.tap()
        expect(page.locator("#collectionName")).to_have_text("すべての本")
        expect(page.locator(".book-title")).to_have_count(2)
        expect(rack).to_be_visible()

    def test_title_search_updates_live_in_each_folder(self):
        page = self.page
        page.locator(".folder-new").tap()
        page.get_by_role("textbox", name="フォルダ名").fill("短編集")
        page.locator("#saveDialog").tap()
        expect(page.locator("#collectionName")).to_contain_text("短編集")
        with page.expect_file_chooser() as chooser:
            page.locator("#addBtn").tap()
        chooser.value.set_files([
            {"name": name, "mimeType": "text/plain", "buffer": b"text"}
            for name in ("冬の旅.txt", "冬の海.txt", "Cafe日記.txt")
        ])
        rows = page.locator(".book:visible")
        expect(rows).to_have_count(3)
        search = page.get_by_role("searchbox", name="本のタイトルで検索")
        search.fill("冬")
        expect(rows).to_have_count(2)
        expect(search).to_be_focused()
        search.press("End")
        search.press_sequentially("の海")
        expect(rows.locator(".book-title")).to_have_text(["冬の海"])
        search.fill("長編")
        expect(rows).to_have_count(0)
        expect(page.get_by_text("一致する本がありません。")).to_be_visible()
        page.locator("#allTab").tap()
        expect(rows.locator(".book-title")).to_have_text(["長編"])
        search.fill("ＣＡＦＥ")
        expect(rows.locator(".book-title")).to_have_text(["Cafe日記"])
        page.get_by_role("button", name="検索をクリア").tap()
        expect(rows).to_have_count(4)
        expect(search).to_be_focused()
        search.fill("冬")
        self.hold_book("冬の旅")
        page.get_by_role("button", name="すべて選択").tap()
        expect(page.locator("#deleteSelection")).to_have_text("2冊を削除")
        search.fill("冬の海")
        expect(page.locator("#deleteSelection")).to_have_text("1冊を削除")
        search.fill("存在しない名前")
        expect(page.locator("#deleteSelection")).to_be_disabled()

    def test_horizontal_reader_does_not_pan_sideways(self):
        page = self.page
        # A long run of source indentation can overflow a phone-sized scrollport.
        text = "# 第一章\n\n" + ("物語の本文。" * 60 + "\n\n") * 40 + " " * 200 + "末尾"
        with page.expect_file_chooser() as chooser:
            page.locator("#addBtn").tap()
        chooser.value.set_files({"name": "横ずれ.md", "mimeType": "text/markdown", "buffer": text.encode()})
        page.locator(".book-open").filter(has_text="横ずれ").tap()
        reader = page.locator("#readerScroll")
        self.swipe(315, 620, -160, -190)
        page.wait_for_function("document.getElementById('readerScroll').scrollTop > 0")
        self.assertEqual(reader.evaluate("el => el.scrollLeft"), 0)
        paragraph = page.locator("#readerContent p").first
        self.assertGreater(paragraph.bounding_box()["x"], 0)
        self.swipe(16, 400, 120)
        expect(page.locator("#contentsPanel")).to_be_visible()
        page.locator("#closeContents").tap()
        page.locator("#setBtn").tap()
        page.get_by_role("button", name="縦書き", exact=True).tap()
        page.locator("#sheetBack").tap(position={"x": 5, "y": 5})
        page.locator("#progSlider").fill("0")
        self.swipe(100, 450, 170, -50)
        page.wait_for_function("Math.abs(document.getElementById('readerScroll').scrollLeft) > 0")
        self.assertEqual(reader.evaluate("el => el.scrollTop"), 0)

    def test_back_to_shelf_during_pending_save(self):
        page = self.page
        page.locator(".book-open").tap()
        page.locator("#progSlider").fill("420")
        # Keep an actual IndexedDB writer active until the shelf is usable again.
        page.evaluate("""() => {
            const tx = db.transaction("books", "readwrite");
            const books = tx.objectStore("books");
            let locked = true;
            window.releaseWriter = () => { locked = false; };
            function hold() {
                if (locked) books.count().onsuccess = hold;
            }
            hold();
        }""")
        try:
            page.locator("#backBtn").tap()
            expect(page.locator("#shelf")).to_be_visible(timeout=1500)
            page.locator(".book-open").tap()
            expect(page.locator("#progPct")).to_have_text("42%")
        finally:
            page.evaluate("releaseWriter()")
        expect(page.locator("#reader")).to_be_visible()
        page.locator("#backBtn").tap()
        page.reload()
        page.locator(".book-open").tap()
        expect(page.locator("#progPct")).to_have_text("42%")

    def test_back_to_shelf_when_progress_save_fails(self):
        page = self.page
        page.locator(".book-open").tap()
        # Fail writes while leaving the previously loaded shelf readable.
        page.evaluate("""() => {
            const transaction = db.transaction.bind(db);
            db.transaction = (stores, mode) => {
                if (mode === "readwrite") throw new DOMException("write failed", "QuotaExceededError");
                return transaction(stores, mode);
            };
        }""")
        page.locator("#progSlider").fill("620")
        page.locator("#backBtn").tap()
        expect(page.locator("#shelf")).to_be_visible(timeout=1500)
        expect(page.locator(".book-title")).to_have_text("長編")
        expect(page.locator("#shelfNotice")).to_contain_text("読書位置を保存できませんでした")
        page.reload()
        page.locator(".book-open").tap()
        expect(page.locator("#progPct")).to_have_text("62%")
