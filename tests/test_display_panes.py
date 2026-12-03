"""display_panes의 화면 계산 로직 테스트. Herdr 서버 없이 실행된다.

    python3 -m unittest discover -s tests
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from display_panes import (  # noqa: E402
    Canvas,
    Pane,
    Rect,
    pane_name,
    panes_from_layout,
    render,
    scale_rect,
)


def layout_pane(pane_id, x, y, width, height, focused=False):
    return {
        "pane_id": pane_id,
        "focused": focused,
        "rect": {"x": x, "y": y, "width": width, "height": height},
    }


class PanesFromLayoutTest(unittest.TestCase):
    """pane.layout 결과를 번호 키가 붙은 pane 목록(panes_from_layout)으로 바꾼다."""

    def test_numbers_panes_top_to_bottom_then_left_to_right(self):
        # 레이아웃 응답의 순서와 상관없이 위→아래, 같은 줄이면 왼쪽→오른쪽 순으로
        # 번호 키(key)를 1부터 붙인다.
        layout = {
            "panes": [
                layout_pane("w1:p3", 0, 20, 100, 20),  # 아래 줄 전체
                layout_pane("w1:p2", 50, 0, 50, 20),  # 위 줄 오른쪽
                layout_pane("w1:p1", 0, 0, 50, 20, focused=True),  # 위 줄 왼쪽
            ]
        }

        panes = panes_from_layout(layout)

        self.assertEqual(
            [(p.pane_id, p.key, p.focused) for p in panes],
            [("w1:p1", "1", True), ("w1:p2", "2", False), ("w1:p3", "3", False)],
        )

    def test_after_ten_digits_uses_letters_without_q(self):
        # 숫자 키 10개(1~9, 0)를 다 쓰면 글자 키를 쓴다. q는 취소 키라서 번호 키(key)로 쓰지 않는다.
        layout = {"panes": [layout_pane(f"w1:p{i}", 0, i, 10, 1) for i in range(18)]}

        keys = [p.key for p in panes_from_layout(layout)]

        self.assertEqual(keys[:10], list("1234567890"))
        self.assertEqual(keys[10:], list("abcdefgh"))
        self.assertNotIn("q", "".join(keys))


class PaneNameTest(unittest.TestCase):
    """pane 제목줄에 보일 이름(pane_name)은 사람이 알아보기 쉬운 값부터 고른다."""

    def test_prefers_manual_label_then_agent_then_title_then_folder(self):
        # 우선순위: 직접 붙인 이름(label) > 에이전트(agent) > 터미널 제목(terminal_title_stripped) > 폴더 이름(cwd)
        full = {
            "label": "logs",
            "agent": "claude",
            "terminal_title_stripped": "vim",
            "cwd": "/Users/me/proj",
        }

        self.assertEqual(pane_name(full), "logs")
        self.assertEqual(pane_name({**full, "label": None}), "claude")
        self.assertEqual(pane_name({**full, "label": None, "agent": None}), "vim")
        self.assertEqual(pane_name({"cwd": "/Users/me/proj/"}), "proj")


class ScaleRectTest(unittest.TestCase):
    """탭 영역 좌표를 팝업 화면 크기에 맞게 늘리거나 줄인다(scale_rect)."""

    def test_side_by_side_panes_meet_without_overlap_after_scaling(self):
        # 탭 영역(area) 100x50을 팝업 200x25로 그린다. 좌우로 나뉜 두 pane은
        # 변환 후에도 왼쪽 pane의 끝(x1)과 오른쪽 pane의 시작(x0)이 같아 겹치거나 비지 않는다.
        area = Rect(0, 0, 100, 50)

        left = scale_rect(Rect(0, 0, 50, 50), area, 200, 25)
        right = scale_rect(Rect(50, 0, 50, 50), area, 200, 25)

        self.assertEqual(left, (0, 0, 100, 25))
        self.assertEqual(right, (100, 0, 200, 25))

    def test_area_offset_is_removed(self):
        # 탭 영역(area)이 사이드바 때문에 (20, 1)에서 시작해도 팝업 화면에서는 (0, 0)부터 그린다.
        area = Rect(20, 1, 100, 40)

        self.assertEqual(scale_rect(Rect(20, 1, 100, 40), area, 100, 40), (0, 0, 100, 40))


class CanvasTest(unittest.TestCase):
    """화면 버퍼(Canvas)는 한글처럼 두 칸을 차지하는 글자를 칸 단위로 다룬다."""

    def test_wide_characters_take_two_cells_and_are_cut_at_limit(self):
        # 폭 6칸 줄에 "가나다라"(8칸)를 쓰면 6칸까지인 "가나다"만 들어간다.
        canvas = Canvas(6, 1)

        canvas.put(0, 0, "가나다라")

        self.assertEqual(canvas.plain_lines(), ["가나다"])

    def test_overwriting_half_of_wide_character_blanks_the_other_half(self):
        # "가"(0~1칸)의 오른쪽 반(1칸)에 "x"를 쓰면 "가"의 남은 반쪽은 공백이 되어 줄 폭이 유지된다.
        canvas = Canvas(4, 1)
        canvas.put(0, 0, "가나")

        canvas.put(1, 0, "x")

        self.assertEqual(canvas.plain_lines(), [" x나"])


class RenderTest(unittest.TestCase):
    """번호 화면 그리기(render)."""

    def test_draws_each_pane_box_title_and_big_number(self):
        # 좌우로 나뉜 두 pane을 40x12 팝업에 그리면 각 칸의 테두리 제목에 번호 키(key)와 이름(name)이,
        # 가운데에 큰 번호가 나온다. 안내줄 없이 팝업의 마지막 줄까지 칸이 차지한다.
        area = Rect(0, 0, 80, 22)
        panes = [
            Pane("w1:p1", Rect(0, 0, 40, 22), True, key="1", name="claude"),
            Pane("w1:p2", Rect(40, 0, 40, 22), False, key="2", name="zsh"),
        ]

        lines = render(panes, area, 40, 12).plain_lines()

        self.assertEqual(lines[0], "┌─ 1 · claude ─────┐┌─ 2 · zsh ────────┐")
        self.assertIn("  ██    ", lines[3])  # 숫자 1의 큰 글씨 첫 줄(".#.")
        self.assertIn("██████", lines[3])  # 숫자 2의 큰 글씨 첫 줄("###")
        self.assertEqual(lines[11], "└──────────────────┘└──────────────────┘")

    def test_preview_shows_latest_lines_that_fit(self):
        # 미리보기(preview)가 칸 안쪽 높이보다 길면 끝쪽(최근 출력)을 보여준다.
        # 끝의 빈 줄은 버린다. 칸이 작아 큰 번호 대신 한 글자 번호를 쓰는 경우다.
        area = Rect(0, 0, 30, 5)
        pane = Pane(
            "w1:p1",
            Rect(0, 0, 30, 5),
            True,
            key="1",
            preview=["old", "new-1", "new-2", "new-3", "", ""],
        )

        # 팝업 5줄을 칸이 모두 차지하고, 테두리를 뺀 안쪽은 3줄이다.
        # 한 글자 번호는 안쪽 28칸의 가운데(테두리 포함 14번째 열)에 놓인다.
        lines = render([pane], area, 30, 5).plain_lines()

        self.assertEqual(lines[1], "│new-1                       │")
        self.assertEqual(lines[2], "│new-2        1              │")
        self.assertEqual(lines[3], "│new-3                       │")


if __name__ == "__main__":
    unittest.main()
