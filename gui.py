import os
import math
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QSplitter, QLineEdit,
    QPushButton, QListWidget, QListWidgetItem, QGraphicsView, QGraphicsScene,
    QGraphicsItem, QGraphicsRectItem, QGraphicsLineItem, QLabel, QFileDialog,
    QProgressBar, QStatusBar, QFrame, QScrollArea, QAbstractItemView, QComboBox,
    QStyle, QDialog
)
from PySide6.QtGui import QColor, QPen, QBrush, QPolygonF, QFont, QPainter
from PySide6.QtCore import Qt, QPointF, QRectF, QThread, Signal, Slot
from scanner import VaultFileScanner, normalize_path
from graph import RelationGraph, calculate_layout

def resource_path(relative_path):
    """PyInstaller에 의해 번들된 리소스 파일의 런타임 경로 반환"""
    import sys
    try:
        base_path = sys._MEIPASS
    except Exception:
        base_path = os.path.abspath(os.path.dirname(__file__))
    return os.path.join(base_path, relative_path)


# --- QSS 테마 스타일 ---
QSS_THEME = """
QMainWindow {
    background-color: #0d1117;
}
QWidget {
    background-color: #0d1117;
    color: #c9d1d9;
    font-family: 'Segoe UI', Malgun Gothic, Arial, sans-serif;
    font-size: 12px;
}
QFrame#RightPane, QFrame#LeftPane {
    background-color: #161b22;
    border: 1px solid #30363d;
    border-radius: 8px;
}
QLabel#TitleLabel {
    font-size: 14px;
    font-weight: bold;
    color: #58a6ff;
    border-bottom: 1px solid #21262d;
    padding-bottom: 6px;
    margin-bottom: 8px;
}
QLabel#SubTitle {
    font-size: 11px;
    color: #8b949e;
}
QListWidget {
    background-color: #0d1117;
    border: 1px solid #30363d;
    border-radius: 6px;
    padding: 4px;
    color: #c9d1d9;
}
QListWidget::item {
    padding: 6px 8px;
    border-radius: 4px;
}
QListWidget::item:hover {
    background-color: #21262d;
}
QListWidget::item:selected {
    background-color: #1f6feb;
    color: #ffffff;
}
QLineEdit {
    background-color: #0d1117;
    border: 1px solid #30363d;
    border-radius: 6px;
    padding: 6px 10px;
    color: #f0f6fc;
}
QLineEdit:focus {
    border: 1px solid #58a6ff;
}
QPushButton {
    background-color: #21262d;
    border: 1px solid #30363d;
    border-radius: 6px;
    padding: 6px 14px;
    color: #c9d1d9;
    font-weight: bold;
}
QPushButton:hover {
    background-color: #30363d;
    color: #f0f6fc;
}
QPushButton:pressed {
    background-color: #1f6feb;
    border-color: #388bfd;
    color: #ffffff;
}
QComboBox {
    background-color: #21262d;
    border: 1px solid #30363d;
    border-radius: 6px;
    padding: 5px 10px;
    color: #c9d1d9;
}
QComboBox::drop-down {
    border: 0px;
}
QProgressBar {
    border: 1px solid #30363d;
    border-radius: 6px;
    text-align: center;
    background-color: #161b22;
    color: #ffffff;
    font-weight: bold;
}
QProgressBar::chunk {
    background-color: #2ea043;
    border-radius: 5px;
}
QStatusBar {
    background-color: #161b22;
    border-top: 1px solid #21262d;
    color: #8b949e;
}
"""

def get_box_intersection(from_x, from_y, to_x, to_y, w=180, h=46):
    """지정된 크기의 사각형 경계면과 직선의 교차점 계산 (박스 크기 확장에 맞춰 기본값 180x46으로 조정)"""
    dx = to_x - from_x
    dy = to_y - from_y
    if abs(dx) < 0.001 and abs(dy) < 0.001:
        return to_x, to_y
        
    half_w = w / 2
    half_h = h / 2
    
    # 사각형의 가로세로 비율과 선의 기울기를 비교하여 교차되는 변(세로 또는 가로) 판별
    if abs(dx) * half_h > abs(dy) * half_w:
        # 좌측 또는 우측 세로변과 교차
        sx = half_w if dx > 0 else -half_w
        sy = sx * dy / dx
        return to_x - sx, to_y - sy
    else:
        # 상단 또는 하단 가로변과 교차
        sy = half_h if dy > 0 else -half_h
        sx = sy * dx / dy
        return to_x - sx, to_y - sy


class GraphView(QGraphicsView):
    """마우스 드래그 팬 및 휠 줌을 지원하는 커스텀 QGraphicsView"""
    def __init__(self, scene, parent=None):
        super().__init__(scene, parent)
        self.setRenderHint(QPainter.Antialiasing)
        self.setRenderHint(QPainter.TextAntialiasing)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setStyleSheet("border: none; background-color: #0d1117;")
        
    def wheelEvent(self, event):
        factor = 1.15 if event.angleDelta().y() > 0 else 0.85
        current_scale = self.transform().m11()
        # 축소/확대 비율 한계 지정 (0.15배 ~ 4.0배)
        if (factor > 1.0 and current_scale < 4.0) or (factor < 1.0 and current_scale > 0.15):
            self.scale(factor, factor)


def check_file_signature(path):
    """CAD 파일 바이너리 헤더 검증 (Magic Bytes 확인)"""
    if not os.path.exists(path):
        return "Unknown (File Missing)", False
        
    try:
        with open(path, 'rb') as f:
            header = f.read(8)
        ext = os.path.splitext(path)[1].lower()
        
        # OLE 시그니처 (구형 Inventor 및 오피스 파일)
        if header.startswith(b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'):
            if ext in {".ipt", ".iam", ".idw", ".ipn"}:
                return "Inventor OLE Compound Document (정상)", True
            return "OLE Compound Document (포맷 확장자 불일치)", False
            
        # ZIP 기반 OpenXML (신형 CAD/오피스 규격)
        if header.startswith(b'PK\x03\x04'):
            return "ZIP-based OpenXML Document (정상)", True
            
        # DWG 시그니처 (AutoCAD 및 캐드 복제품)
        if header.startswith(b'AC10'):
            version = header[2:6].decode('latin-1', errors='ignore')
            dwg_versions = {
                "32": "AutoCAD 2018/2019/2020",
                "31": "AutoCAD 2015/2016/2017",
                "27": "AutoCAD 2013/2014",
                "24": "AutoCAD 2010/2011/2012",
                "21": "AutoCAD 2007/2008/2009",
                "18": "AutoCAD 2004/2005/2006",
                "15": "AutoCAD 2000"
            }
            ver_name = dwg_versions.get(version, f"AutoCAD (Ver {version})")
            if ext == ".dwg":
                return f"{ver_name} 파일 (정상)", True
            return f"{ver_name} 파일 (포맷 확장자 불일치)", False
            
        # Inventor 프로젝트 파일 (.ipj)
        if ext == ".ipj":
            if b'<' in header or b'xml' in header:
                return "Inventor Project XML File (정상)", True
            return "Text/XML File", True
            
        return f"Unknown Header Magic ({header.hex().upper()})", False
    except Exception as e:
        return f"읽기 실패: {e}", False


class FileAnalysisDialog(QDialog):
    """1000만원대 상용 소프트웨어급 정밀 무결성 분석 및 진단 다이얼로그"""
    def __init__(self, node_id, graph, parent=None):
        super().__init__(parent)
        self.node_id = node_id
        self.graph = graph
        self.node = graph.nodes.get(node_id)
        
        # 창 아이콘 설정
        from PySide6.QtGui import QIcon
        icon_path = resource_path("app_icon.ico")
        if os.path.exists(icon_path):
            self.setWindowIcon(QIcon(icon_path))
            
        self.setWindowTitle(f"정밀 무결성 분석 - {self.node.file_name if self.node else os.path.basename(node_id)}")
        self.resize(720, 520)
        self.setStyleSheet("""
            QDialog {
                background-color: #0d1117;
            }
            QTabWidget::pane {
                border: 1px solid #30363d;
                background-color: #161b22;
                border-radius: 6px;
                padding: 10px;
            }
            QTabBar::tab {
                background-color: #21262d;
                color: #8b949e;
                border: 1px solid #30363d;
                border-bottom: none;
                border-top-left-radius: 6px;
                border-top-right-radius: 6px;
                padding: 8px 16px;
                margin-right: 2px;
            }
            QTabBar::tab:selected {
                background-color: #161b22;
                color: #f0f6fc;
                border-bottom: 2px solid #58a6ff;
            }
            QTableWidget {
                background-color: #0d1117;
                border: 1px solid #30363d;
                color: #c9d1d9;
                gridline-color: #21262d;
            }
            QTableWidget QHeaderView::section {
                background-color: #161b22;
                color: #f0f6fc;
                border: 1px solid #30363d;
                padding: 6px;
                font-weight: bold;
            }
            QTextBrowser {
                background-color: #0d1117;
                border: 1px solid #30363d;
                border-radius: 6px;
                color: #c9d1d9;
                font-family: Consolas, 'Courier New', monospace;
                font-size: 12px;
                line-height: 1.6;
            }
        """)
        
        self.init_ui()
        
    def init_ui(self):
        from PySide6.QtWidgets import QFormLayout, QHeaderView, QTableWidget, QTableWidgetItem, QTextBrowser, QTabWidget, QVBoxLayout
        
        layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)
        
        # 1. 속성 탭
        prop_tab = QWidget()
        prop_layout = QFormLayout(prop_tab)
        prop_layout.setContentsMargins(15, 15, 15, 15)
        prop_layout.setSpacing(12)
        
        def add_prop(label_txt, val_txt):
            lbl = QLabel(f"<b>{label_txt}:</b>")
            lbl.setStyleSheet("color: #8b949e;")
            val = QLabel(val_txt)
            val.setStyleSheet("color: #f0f6fc;")
            val.setTextInteractionFlags(Qt.TextSelectableByMouse)
            prop_layout.addRow(lbl, val)
            
        add_prop("파일명", self.node.file_name)
        add_prop("절대 경로", self.node.full_path)
        add_prop("디렉토리", self.node.directory)
        
        size_kb = self.node.file_size / 1024.0
        size_str = f"{size_kb:.2f} KB" if size_kb < 1024 else f"{(size_kb/1024.0):.2f} MB"
        add_prop("파일 용량", size_str)
        
        import datetime
        mtime = "-"
        if self.node.last_modified:
            mtime = datetime.datetime.fromtimestamp(self.node.last_modified).strftime('%Y-%m-%d %H:%M:%S')
        add_prop("최종 수정일", mtime)
        add_prop("디스크 존재 여부", "정상 존재" if self.node.exists else "참조 유실 (Missing)")
        add_prop("의존 구조 상태", "로컬 프로젝트 파일" if not self.node.is_external else "외부 부품/의존성")
        
        self.tabs.addTab(prop_tab, "파일 속성 (Properties)")
        
        # 2. 참조 탭
        ref_tab = QWidget()
        ref_layout = QVBoxLayout(ref_tab)
        
        self.ref_table = QTableWidget()
        self.ref_table.setColumnCount(4)
        self.ref_table.setHorizontalHeaderLabels(["파일명", "의존 관계", "무결성 상태", "절대 경로"])
        self.ref_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.ref_table.horizontalHeader().setStretchLastSection(True)
        self.ref_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.ref_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        ref_layout.addWidget(self.ref_table)
        
        self.populate_ref_table()
        self.tabs.addTab(ref_tab, "참조 구조 (References)")
        
        # 3. 진단 탭
        diag_tab = QWidget()
        diag_layout = QVBoxLayout(diag_tab)
        
        self.diag_browser = QTextBrowser()
        diag_layout.addWidget(self.diag_browser)
        
        self.run_diagnostics()
        self.tabs.addTab(diag_tab, "정밀 분석 로그 (Diagnostics)")
        
    def populate_ref_table(self):
        children = self.graph.get_out_edges(self.node_id)
        parents = self.graph.get_in_edges(self.node_id)
        
        row_count = len(children) + len(parents)
        self.ref_table.setRowCount(row_count)
        
        row = 0
        for p_key, rel_type in parents:
            p_node = self.graph.nodes.get(p_key)
            name = p_node.file_name if p_node else os.path.basename(p_key)
            status = "정상" if (p_node and p_node.exists) else "오류"
            path = p_node.full_path if p_node else p_key
            
            self.ref_table.setItem(row, 0, QTableWidgetItem(name))
            self.ref_table.setItem(row, 1, QTableWidgetItem(f"Parent ({rel_type})"))
            self.ref_table.setItem(row, 2, QTableWidgetItem(status))
            self.ref_table.setItem(row, 3, QTableWidgetItem(path))
            
            if status == "오류":
                self.ref_table.item(row, 2).setForeground(QColor("#f85149"))
            else:
                self.ref_table.item(row, 2).setForeground(QColor("#56d364"))
            row += 1
            
        for c_key, rel_type in children:
            c_node = self.graph.nodes.get(c_key)
            name = c_node.file_name if c_node else os.path.basename(c_key)
            status = "정상" if (c_node and c_node.exists) else "오류 (유실)"
            path = c_node.full_path if c_node else c_key
            
            self.ref_table.setItem(row, 0, QTableWidgetItem(name))
            self.ref_table.setItem(row, 1, QTableWidgetItem(f"Child ({rel_type})"))
            self.ref_table.setItem(row, 2, QTableWidgetItem(status))
            self.ref_table.setItem(row, 3, QTableWidgetItem(path))
            
            if "오류" in status:
                self.ref_table.item(row, 2).setForeground(QColor("#f85149"))
            else:
                self.ref_table.item(row, 2).setForeground(QColor("#56d364"))
            row += 1
            
    def run_diagnostics(self):
        from collections import deque
        html = []
        html.append("<html><body>")
        html.append("<h3 style='color: #58a6ff; margin-bottom: 5px;'>CAD 무결성 진단 레포트</h3>")
        html.append(f"<p style='color: #8b949e;'><b>검사 대상:</b> {self.node.full_path}</p>")
        html.append("<hr style='border: 1px solid #30363d; margin-top: 10px; margin-bottom: 15px;'/>")
        html.append("<ul style='line-height: 1.8;'>")
        
        # 1. 파일 검증
        if self.node.exists:
            html.append("<li><span style='color: #56d364;'>[PASS]</span> <b>물리적 파일 존재:</b> 디스크 상에 정상적으로 존재합니다.</li>")
        else:
            html.append("<li><span style='color: #f85149;'>[CRITICAL]</span> <b>물리적 파일 존재:</b> 파일이 디스크 상에 존재하지 않습니다! (가져오기 누락 또는 경로 이동 오류)</li>")
            
        # 2. 파일 시그니처 분석
        sig_name, sig_ok = check_file_signature(self.node_id)
        if sig_ok:
            html.append(f"<li><span style='color: #56d364;'>[PASS]</span> <b>바이너리 매직 바이트 검증:</b> {sig_name}</li>")
        else:
            if not self.node.exists:
                html.append("<li><span style='color: #8b949e;'>[SKIP]</span> <b>바이너리 매직 바이트 검증:</b> 파일 유실로 분석을 건너뜁니다.</li>")
            else:
                html.append(f"<li><span style='color: #f85149;'>[CRITICAL]</span> <b>바이너리 매직 바이트 검증:</b> {sig_name} (파일 헤더가 손상되었거나 확장자 위조 가능성 존재)</li>")
                
        # 3. 경로 길이 분석
        if len(self.node_id) > 260:
            html.append(f"<li><span style='color: #f0883e;'>[WARNING]</span> <b>파일 경로 한계 검사:</b> 경로 길이가 {len(self.node_id)}자로 너무 깁니다. (Windows API 한계 260자 초과로 인한 동기화 실패 우려)</li>")
        else:
            html.append(f"<li><span style='color: #56d364;'>[PASS]</span> <b>파일 경로 한계 검사:</b> 경로 길이가 정상입니다. ({len(self.node_id)} / 260 자)</li>")
            
        # 4. 문자열 오류 검사
        invalid_chars = set('\\/:*?\"<>|')
        has_invalid = any(c in invalid_chars for c in self.node.file_name)
        if has_invalid:
            html.append("<li><span style='color: #f0883e;'>[WARNING]</span> <b>파일명 문자셋 검사:</b> 파일 이름에 허용되지 않는 특수문자 또는 빈칸이 존재합니다.</li>")
        else:
            html.append("<li><span style='color: #56d364;'>[PASS]</span> <b>파일명 문자셋 검사:</b> 파일 이름 문자셋 검증 통과.</li>")
            
        # 5. 파일 크기 검사
        if self.node.exists:
            if self.node.file_size == 0:
                html.append("<li><span style='color: #f85149;'>[CRITICAL]</span> <b>파일 용량 검증:</b> 0바이트 빈 파일입니다! 정상적으로 저장되지 않았거나 데이터 손상입니다.</li>")
            elif self.node.file_size > 500 * 1024 * 1024:
                html.append("<li><span style='color: #f0883e;'>[WARNING]</span> <b>파일 용량 검증:</b> 파일 크기가 500MB를 초과하는 과대 용량 파일입니다. 로딩 성능 저하를 방지하기 위해 스타일 정리 및 분리가 필요합니다.</li>")
            else:
                html.append("<li><span style='color: #56d364;'>[PASS]</span> <b>파일 용량 검증:</b> 파일 크기 정상 범위 내 존재.</li>")
        else:
            html.append("<li><span style='color: #8b949e;'>[SKIP]</span> <b>파일 용량 검증:</b> 파일 유실로 검사를 건너뜁니다.</li>")
            
        # 6. 의존성 무결성 검사
        children = self.graph.get_out_edges(self.node_id)
        missing_children = []
        for c_key, _ in children:
            c_node = self.graph.nodes.get(c_key)
            if not c_node or not c_node.exists:
                missing_children.append(os.path.basename(c_key))
                
        if missing_children:
            missing_str = ", ".join(missing_children)
            html.append(f"<li><span style='color: #f85149;'>[CRITICAL]</span> <b>의존성 링크 검사:</b> 자식 부품 중 <b>{len(missing_children)}건</b>이 유실되었습니다! 누락 부품: [{missing_str}]</li>")
        else:
            if children:
                html.append(f"<li><span style='color: #56d364;'>[PASS]</span> <b>의존성 링크 검사:</b> 참조하는 모든 자식 노드({len(children)}개)가 정상 보존되었습니다.</li>")
            else:
                html.append("<li><span style='color: #56d364;'>[PASS]</span> <b>의존성 링크 검사:</b> 하위 참조가 없는 독립 단품 파트입니다.</li>")
                
        # 7. 중복 파일명 검사
        duplicates = []
        for k, v in self.graph.nodes.items():
            if k != self.node_id and v.file_name.lower() == self.node.file_name.lower():
                duplicates.append(v.full_path)
                
        if duplicates:
            html.append(f"<li><span style='color: #f0883e;'>[WARNING]</span> <b>중복 명칭 검사:</b> 동일한 이름을 지닌 중복 파일이 {len(duplicates)}개 검출되었습니다. 체크인 충돌을 막기 위해 고유 이름을 재설정해야 합니다.</li>")
        else:
            html.append("<li><span style='color: #56d364;'>[PASS]</span> <b>중복 명칭 검사:</b> 프로젝트 디렉토리 내 단 하나뿐인 고유 명칭입니다.</li>")
            
        # 8. 순환 링크 검사 (무한 루프 방지)
        is_cyclic = False
        visited = set()
        queue = deque([self.node_id])
        while queue:
            curr = queue.popleft()
            for target, _ in self.graph.get_out_edges(curr):
                if target == self.node_id:
                    is_cyclic = True
                    break
                if target not in visited:
                    visited.add(target)
                    queue.append(target)
            if is_cyclic:
                break
                
        if is_cyclic:
            html.append("<li><span style='color: #f85149;'>[CRITICAL]</span> <b>순환 링크 검사:</b> 순환(Circular) 참조 루프가 형성되었습니다! 어셈블리 갱신 오류 및 시스템 폭주를 유발하므로 참조 제거가 필수적입니다.</li>")
        else:
            html.append("<li><span style='color: #56d364;'>[PASS]</span> <b>순환 링크 검사:</b> 순환 고리가 존재하지 않는 올바른 위상 순서입니다.</li>")
            
        html.append("</ul>")
        html.append("</body></html>")
        
        self.diag_browser.setHtml("\n".join(html))


class StyleLibraryEditDialog(QDialog):
    """Autodesk Inventor 프로젝트(.ipj) 스타일 라이브러리 설정을 수정하는 다용도 다이얼로그"""
    def __init__(self, current_val, parent=None):
        super().__init__(parent)
        self.setWindowTitle("스타일 라이브러리 설정 수정")
        self.resize(380, 160)
        
        # 창 아이콘 설정
        from PySide6.QtGui import QIcon
        icon_path = resource_path("app_icon.ico")
        if os.path.exists(icon_path):
            self.setWindowIcon(QIcon(icon_path))
        self.setStyleSheet("""
            QDialog {
                background-color: #0d1117;
            }
            QLabel {
                color: #c9d1d9;
                font-size: 12px;
            }
            QComboBox {
                background-color: #21262d;
                border: 1px solid #30363d;
                border-radius: 6px;
                padding: 6px;
                color: #f0f6fc;
            }
            QPushButton {
                background-color: #21262d;
                border: 1px solid #30363d;
                border-radius: 6px;
                padding: 6px 14px;
                color: #c9d1d9;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #30363d;
                color: #f0f6fc;
            }
        """)
        
        self.init_ui(current_val)
        
    def init_ui(self, current_val):
        from PySide6.QtWidgets import QVBoxLayout, QHBoxLayout, QComboBox
        layout = QVBoxLayout(self)
        layout.setContentsMargins(15, 15, 15, 15)
        layout.setSpacing(12)
        
        lbl = QLabel("<b>인벤터 스타일 라이브러리 사용 설정 선택:</b>")
        layout.addWidget(lbl)
        
        self.combo = QComboBox()
        self.combo.addItem("Read Only (읽기 전용 - 권장)", "Read Only")
        self.combo.addItem("Yes (읽기 및 쓰기 허용)", "Yes")
        self.combo.addItem("No (스타일 라이브러리 비활성화)", "No")
        
        # 설정된 값에 맞춰 인덱스 지정
        norm_val = str(current_val).strip().lower()
        if norm_val == 'yes':
            self.combo.setCurrentIndex(1)
        elif norm_val == 'no':
            self.combo.setCurrentIndex(2)
        else:
            self.combo.setCurrentIndex(0)
            
        layout.addWidget(self.combo)
        
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        
        self.ok_btn = QPushButton("적용")
        self.ok_btn.clicked.connect(self.accept)
        self.cancel_btn = QPushButton("취소")
        self.cancel_btn.clicked.connect(self.reject)
        
        btn_layout.addWidget(self.ok_btn)
        btn_layout.addWidget(self.cancel_btn)
        layout.addLayout(btn_layout)
        
    def get_selected_value(self):
        return self.combo.currentData()


class PasswordDialog(QDialog):
    """프로그램 시작 전 보안 강화를 위한 비밀번호 검증 대화상자"""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("보안 인증")
        self.resize(320, 150)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint) # 도움말 ? 버튼 제거
        
        # 창 아이콘 설정
        from PySide6.QtGui import QIcon
        icon_path = resource_path("app_icon.ico")
        if os.path.exists(icon_path):
            self.setWindowIcon(QIcon(icon_path))
        
        # 메인 윈도우와 동일한 QSS 테마 적용
        self.setStyleSheet("""
            QDialog {
                background-color: #0d1117;
                border: 1px solid #30363d;
            }
            QLabel {
                color: #c9d1d9;
                font-family: 'Segoe UI', Malgun Gothic, Arial, sans-serif;
                font-size: 12px;
            }
            QLineEdit {
                background-color: #0d1117;
                border: 1px solid #30363d;
                border-radius: 6px;
                padding: 6px 10px;
                color: #f0f6fc;
                font-size: 13px;
            }
            QLineEdit:focus {
                border: 1px solid #58a6ff;
            }
            QPushButton {
                background-color: #21262d;
                border: 1px solid #30363d;
                border-radius: 6px;
                padding: 6px 14px;
                color: #c9d1d9;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #30363d;
                color: #f0f6fc;
            }
            QPushButton:pressed {
                background-color: #1f6feb;
                border-color: #388bfd;
                color: #ffffff;
            }
        """)
        
        self.init_ui()
        
    def init_ui(self):
        from PySide6.QtWidgets import QVBoxLayout, QHBoxLayout, QLineEdit
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)
        
        lbl = QLabel("<b>프로젝트 분석기 접근 비밀번호 입력:</b>")
        layout.addWidget(lbl)
        
        self.pw_input = QLineEdit()
        self.pw_input.setEchoMode(QLineEdit.Password)
        self.pw_input.setPlaceholderText("비밀번호를 입력하세요...")
        self.pw_input.returnPressed.connect(self.check_password)
        layout.addWidget(self.pw_input)
        
        self.error_lbl = QLabel("")
        self.error_lbl.setStyleSheet("color: #ff7b72; font-size: 11px;")
        layout.addWidget(self.error_lbl)
        
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        
        self.login_btn = QPushButton("인증")
        self.login_btn.clicked.connect(self.check_password)
        self.cancel_btn = QPushButton("종료")
        self.cancel_btn.clicked.connect(self.reject)
        
        btn_layout.addWidget(self.login_btn)
        btn_layout.addWidget(self.cancel_btn)
        layout.addLayout(btn_layout)
        
    def check_password(self):
        if self.pw_input.text() == "4652":
            self.accept()
        else:
            self.error_lbl.setText("비밀번호가 올바르지 않습니다.")
            self.pw_input.clear()
            self.pw_input.setFocus()


class NodeItem(QGraphicsRectItem):
    """개별 파일을 시각화하는 프리미엄 카드 디자인의 노드 아이템 (가로 180, 세로 46으로 확장하여 텍스트 잘림 현상 방지)"""
    def __init__(self, node_id, label, ext, in_deg, out_deg, exists, is_external, x, y, double_click_callback, graph, in_cycle=False):
        self.w, self.h = 180, 46
        super().__init__(-self.w/2, -self.h/2, self.w, self.h)
        
        self.node_id = node_id
        self.label = label
        self.ext = ext
        self.in_degree = in_deg
        self.out_degree = out_deg
        self.exists = exists
        self.is_external = is_external
        self.double_click_callback = double_click_callback
        self.graph = graph
        self.in_cycle = in_cycle
        
        self.setPos(x, y)
        self.setAcceptHoverEvents(True)
        
        # 노드 테마 색상 설정
        self.bg_color = self.get_node_color()
        self.setBrush(QBrush(QColor("#161b22")))
        self.setPen(QPen(QColor("#30363d"), 1))
        
    def get_node_color(self):
        if not self.exists:
            return QColor("#f85149")  # 누락된 파일: 밝은 빨간색
        if self.is_external:
            return QColor("#f0883e")  # 외부 의존성 파일: 밝은 오렌지색
            
        colors = {
            ".iam": QColor("#388bfd"),  # 어셈블리: 밝은 파란색
            ".ipt": QColor("#56d364"),  # 단품: 밝은 초록색
            ".idw": QColor("#e3b341"),  # 도면: 밝은 황갈색
            ".ipn": QColor("#a371f7"),  # 프리젠테이션: 밝은 보라색
            ".dwg": QColor("#ff7b72"),  # AutoCAD 도면: 연분홍색
            ".ipj": QColor("#8b949e")   # 프로젝트 파일: 연회색
        }
        return colors.get(self.ext, QColor("#8b949e"))

    def paint(self, painter, option, widget=None):
        painter.setRenderHint(QPainter.Antialiasing)
        
        # 1. 카드 배경 그리기 (Hover 시 테두리 파란색으로 하이라이트, 순환참조 시 빨간 점선 테두리)
        rect = self.rect()
        if self.in_cycle:
            # 순환참조 노드는 두꺼운 붉은색 점선 테두리로 강조
            pen = QPen(QColor("#ff7b72"), 1.6, Qt.DashLine)
            painter.setPen(pen)
        elif option.state & QStyle.State_MouseOver:
            painter.setPen(QPen(QColor("#58a6ff"), 1.2))
        else:
            painter.setPen(self.pen())
            
        painter.setBrush(self.brush())
        painter.drawRoundedRect(rect, 6, 6)
        
        # 2. 좌측 세로 컬러 스트립 그리기 (마스크 클리핑 적용하여 라운딩 유지)
        painter.save()
        from PySide6.QtGui import QPainterPath
        clip_path = QPainterPath()
        clip_path.addRoundedRect(rect, 6, 6)
        painter.setClipPath(clip_path)
        
        bar_rect = QRectF(-self.w/2, -self.h/2, 6, self.h)
        painter.fillRect(bar_rect, QBrush(self.bg_color))
        painter.restore()
        
        # 3. 텍스트 드로잉
        painter.setPen(QColor("#f0f6fc"))
        
        # 3-1. 파일명 (두껍게, 좌측 정렬)
        font = QFont("Segoe UI", 9, QFont.Bold)
        painter.setFont(font)
        metrics = painter.fontMetrics()
        elided = metrics.elidedText(self.label, Qt.ElideRight, self.w - 24)
        painter.drawText(int(-self.w/2) + 15, int(-self.h/2) + 6, self.w - 24, 18, Qt.AlignLeft | Qt.AlignVCenter, elided)
        
        # 3-2. 타입 및 연결 차수 정보 (작게, 좌측 정렬)
        sub_font = QFont("Segoe UI", 7.5)
        painter.setFont(sub_font)
        painter.setPen(QColor("#8b949e"))
        
        type_str = self.ext[1:].upper() if self.ext else "FILE"
        sub_text = f"{type_str} | In:{self.in_degree} Out:{self.out_degree}"
        painter.drawText(int(-self.w/2) + 15, int(-self.h/2) + 24, self.w - 24, 14, Qt.AlignLeft | Qt.AlignVCenter, sub_text)

    def hoverEnterEvent(self, event):
        """마우스 진입 시 의존성 경로(상위 조상 및 하위 자손)에 해당하지 않는 노드/엣지 디밍 처리"""
        scene = self.scene()
        if scene:
            # 1. 하위 자손 노드 추적 (BFS)
            descendants = set()
            queue = [self.node_id]
            while queue:
                curr = queue.pop(0)
                if curr not in descendants:
                    descendants.add(curr)
                    for target, _ in self.graph.get_out_edges(curr):
                        if target not in descendants:
                            queue.append(target)
                            
            # 2. 상위 조상 노드 추적 (BFS)
            ancestors = set()
            queue = [self.node_id]
            while queue:
                curr = queue.pop(0)
                if curr not in ancestors:
                    ancestors.add(curr)
                    for source, _ in self.graph.get_in_edges(curr):
                        if source not in ancestors:
                            queue.append(source)
                            
            # 하이라이트할 연결 집합
            connected = descendants.union(ancestors)
            
            # 3. 그래픽 씬의 아이템들의 투명도 제어
            for item in scene.items():
                if isinstance(item, NodeItem):
                    if item.node_id in connected:
                        item.setOpacity(1.0)
                    else:
                        item.setOpacity(0.15)
                elif isinstance(item, EdgeItem):
                    if hasattr(item, 'source_path') and hasattr(item, 'target_path'):
                        sn = normalize_path(item.source_path)
                        dn = normalize_path(item.target_path)
                        # 해당 에지가 하이라이트 노드 경로 사이에 있는 경우 강조
                        if sn in connected and dn in connected:
                            item.setOpacity(1.0)
                            item.setPen(QPen(item.pen_color, 1.8))
                        else:
                            item.setOpacity(0.08)
        super().hoverEnterEvent(event)

    def hoverLeaveEvent(self, event):
        """마우스가 나갈 때 모든 아이템의 투명도를 원래 상태로 복원"""
        scene = self.scene()
        if scene:
            for item in scene.items():
                if isinstance(item, NodeItem):
                    item.setOpacity(1.0)
                elif isinstance(item, EdgeItem):
                    item.setOpacity(0.5)
                    item.setPen(QPen(item.pen_color, 1.2))
        super().hoverLeaveEvent(event)


    def contextMenuEvent(self, event):
        from PySide6.QtWidgets import QMenu
        from PySide6.QtGui import QAction
        
        menu = QMenu()
        menu.setStyleSheet("""
            QMenu {
                background-color: #161b22;
                color: #c9d1d9;
                border: 1px solid #30363d;
                border-radius: 6px;
                padding: 4px;
            }
            QMenu::item {
                padding: 6px 20px;
                border-radius: 4px;
            }
            QMenu::item:selected {
                background-color: #1f6feb;
                color: #ffffff;
            }
            QMenu::separator {
                height: 1px;
                background-color: #30363d;
                margin: 4px 0px;
            }
        """)
        
        focus_action = QAction("이 노드를 중심으로 정렬 (Focus)", menu)
        focus_action.triggered.connect(lambda: self.double_click_callback(self.node_id))
        menu.addAction(focus_action)
        
        menu.addSeparator()
        
        explorer_action = QAction("윈도우 탐색기에서 보기", menu)
        explorer_action.triggered.connect(self.show_in_explorer)
        menu.addAction(explorer_action)
        
        if self.exists:
            inventor_action = QAction("Autodesk Inventor에서 열기", menu)
            inventor_action.triggered.connect(self.open_in_inventor)
            menu.addAction(inventor_action)
            
        menu.addSeparator()
        
        analysis_action = QAction("정밀 무결성 분석 및 로그 보기", menu)
        analysis_action.triggered.connect(self.show_file_analysis)
        menu.addAction(analysis_action)
        
        copy_action = QAction("파일 절대 경로 복사", menu)
        copy_action.triggered.connect(self.copy_path_to_clipboard)
        menu.addAction(copy_action)

        
        menu.exec(event.screenPos())
        
    def show_in_explorer(self):
        import subprocess
        norm_path = os.path.normpath(self.node_id)
        subprocess.run(['explorer', '/select,', norm_path])
        
    def open_in_inventor(self):
        import os
        try:
            os.startfile(self.node_id)
        except Exception as e:
            # 기본 연동된 앱이 없는 경우 탐색기 에러 무시
            pass
        
    def copy_path_to_clipboard(self):
        from PySide6.QtWidgets import QApplication
        QApplication.clipboard().setText(self.node_id)
        
    def show_file_analysis(self):
        dialog = FileAnalysisDialog(self.node_id, self.graph)
        dialog.exec()

    def mouseDoubleClickEvent(self, event):
        self.double_click_callback(self.node_id)
        super().mouseDoubleClickEvent(event)


class EdgeItem(QGraphicsLineItem):
    """참조 관계를 표시하는 화살표 간선 아이템"""
    def __init__(self, from_x, from_y, to_x, to_y, rel_type, source_path="", target_path=""):
        # 대상 노드의 바운더리 박스 경계선을 계산하여 화살표 안 보이게 겹치는 일 방지
        self.ix, self.iy = get_box_intersection(from_x, from_y, to_x, to_y)
        
        # 화살표 끝이 보더 라인에 너무 바짝 붙지 않도록 조정
        dx = self.ix - from_x
        dy = self.iy - from_y
        length = math.sqrt(dx*dx + dy*dy)
        if length > 5:
            ux, uy = dx/length, dy/length
            self.ix -= ux * 3
            self.iy -= uy * 3
            
        super().__init__(from_x, from_y, self.ix, self.iy)
        self.rel_type = rel_type
        self.from_x = from_x
        self.from_y = from_y
        self.source_path = source_path
        self.target_path = target_path
        
        # 기본 간선 선 스타일 지정
        self.pen_color = QColor("#58a6ff") if rel_type == "Assembly" else QColor("#8b949e")
        self.setPen(QPen(self.pen_color, 1.2))
        self.setOpacity(0.5)

        
    def paint(self, painter, option, widget=None):
        super().paint(painter, option, widget)
        
        # 화살표 촉 그리기
        dx = self.ix - self.from_x
        dy = self.iy - self.from_y
        length = math.sqrt(dx*dx + dy*dy)
        if length < 5:
            return
            
        ux, uy = dx/length, dy/length
        
        # 화살표 날개 위치 계산
        base_x = self.ix - ux * 8
        base_y = self.iy - uy * 8
        px, py = -uy * 4.5, ux * 4.5
        
        tip = QPointF(self.ix, self.iy)
        left = QPointF(base_x + px, base_y + py)
        right = QPointF(base_x - px, base_y - py)
        
        polygon = QPolygonF([tip, left, right])
        
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setBrush(QBrush(self.pen_color))
        painter.setPen(QPen(self.pen_color))
        painter.drawPolygon(polygon)


class ScanWorker(QThread):
    """폴더 탐색 및 참조 분석 비동기 처리용 백그라운드 스레드"""
    progress = Signal(int, str)
    finished = Signal(list, list, list)

    def __init__(self, scanner, root_dir):
        super().__init__()
        self.scanner = scanner
        self.root_dir = root_dir

    def run(self):
        try:
            # 1. 파일 탐색
            def discover_prog(count, msg):
                self.progress.emit(min(45, int(count / 100)), msg)
                
            files, folders = self.scanner.discover_files(self.root_dir, discover_prog)
            
            # 2. 참조 분석
            def extract_prog(count, msg):
                ratio = count / len(files) if files else 1.0
                self.progress.emit(45 + int(ratio * 55), msg)
                
            relations = self.scanner.extract_references(files, self.root_dir, extract_prog)
            self.finished.emit(files, folders, relations)
        except Exception as e:
            self.progress.emit(-1, f"오류 발생: {e}")


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Link Doctor - CAD Reference Link Analyzer")
        self.resize(1200, 750)
        self.setStyleSheet(QSS_THEME)

        # 윈도우 아이콘 로드 및 설정
        from PySide6.QtGui import QIcon
        icon_path = resource_path("app_icon.ico")
        if os.path.exists(icon_path):
            self.setWindowIcon(QIcon(icon_path))

        self.scanner = VaultFileScanner(self.log_status)
        self.graph = RelationGraph()
        self.current_focus_node = None
        self.selected_file_path = None
        self.cycle_nodes = set()
        self.ipj_files = []

        self.init_ui()


    def init_ui(self):
        # 메인 레이아웃 구성
        main_widget = QWidget()
        self.setCentralWidget(main_widget)
        main_layout = QVBoxLayout(main_widget)
        main_layout.setContentsMargins(10, 10, 10, 10)
        main_layout.setSpacing(8)

        # --- 상단 탑바 (프로젝트 로드) ---
        top_bar = QHBoxLayout()
        top_bar.setSpacing(6)
        
        self.dir_input = QLineEdit()
        self.dir_input.setPlaceholderText("검사할 Vault 작업 디렉토리 경로를 선택하세요...")
        # 기본 테스트 경로 사전 자동 입력
        default_test_path = r"S:\김지원\Desktop\한울_볼트2024_솔루션\VaultManager"
        if os.path.exists(default_test_path):
            self.dir_input.setText(default_test_path)
            
        browse_btn = QPushButton("찾아보기...")
        browse_btn.clicked.connect(self.browse_folder)
        
        self.scan_btn = QPushButton("프로젝트 분석")
        self.scan_btn.clicked.connect(self.start_project_scan)
        
        self.export_btn = QPushButton("보고서 내보내기")
        self.export_btn.clicked.connect(self.export_csv_report)
        self.export_btn.setEnabled(False)
        
        top_bar.addWidget(self.dir_input, 1)
        top_bar.addWidget(browse_btn)
        top_bar.addWidget(self.scan_btn)
        top_bar.addWidget(self.export_btn)
        main_layout.addLayout(top_bar)


        # --- 중간 스플리터 (3단 분할 레이아웃) ---
        splitter = QSplitter(Qt.Horizontal)
        main_layout.addWidget(splitter, 1)

        # 1) 좌측 패널: 검색 및 파일 목록
        left_pane = QFrame()
        left_pane.setObjectName("LeftPane")
        left_layout = QVBoxLayout(left_pane)
        left_layout.setContentsMargins(8, 8, 8, 8)
        left_layout.setSpacing(6)

        left_title = QLabel("파일 목록")
        left_title.setObjectName("TitleLabel")
        left_layout.addWidget(left_title)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("파일명 또는 경로 검색...")
        self.search_input.textChanged.connect(self.filter_file_list)
        left_layout.addWidget(self.search_input)

        self.file_list = QListWidget()
        self.file_list.itemSelectionChanged.connect(self.on_file_selected)
        left_layout.addWidget(self.file_list)
        
        self.file_count_lbl = QLabel("총 0개 파일")
        self.file_count_lbl.setObjectName("SubTitle")
        left_layout.addWidget(self.file_count_lbl)

        # 2) 중앙 패널: 그래픽 뷰어 및 제어
        center_widget = QWidget()
        center_layout = QVBoxLayout(center_widget)
        center_layout.setContentsMargins(0, 0, 0, 0)
        center_layout.setSpacing(6)

        # 그래픽 제어바
        graph_ctrl_bar = QHBoxLayout()
        graph_ctrl_bar.addWidget(QLabel("참조 깊이 (Depth):"))
        self.depth_combo = QComboBox()
        self.depth_combo.addItems(["1단계 (직접 참조)", "2단계 (기본값)", "3단계", "4단계"])
        self.depth_combo.setCurrentIndex(1)
        self.depth_combo.currentIndexChanged.connect(self.on_depth_changed)
        graph_ctrl_bar.addWidget(self.depth_combo)
        graph_ctrl_bar.addStretch()
        
        reset_zoom_btn = QPushButton("화면 맞춤")
        reset_zoom_btn.clicked.connect(self.reset_graph_view)
        graph_ctrl_bar.addWidget(reset_zoom_btn)
        center_layout.addLayout(graph_ctrl_bar)

        # 관계 캔버스
        self.scene = QGraphicsScene()
        self.graphics_view = GraphView(self.scene)
        center_layout.addWidget(self.graphics_view, 1)

        # 3) 우측 패널: 상세 메타데이터 정보
        right_pane = QFrame()
        right_pane.setObjectName("RightPane")
        right_layout = QVBoxLayout(right_pane)
        right_layout.setContentsMargins(8, 8, 8, 8)
        right_layout.setSpacing(6)

        right_title = QLabel("링크 인스펙터")
        right_title.setObjectName("TitleLabel")
        right_layout.addWidget(right_title)

        # 메타데이터 카드
        self.info_name = QLabel("파일을 선택하세요.")
        self.info_name.setStyleSheet("font-weight: bold; font-size: 13px; color: #f0f6fc;")
        self.info_path = QLineEdit()
        self.info_path.setReadOnly(True)
        self.info_path.setStyleSheet("background-color: #0d1117; font-size: 10px; color: #8b949e;")
        
        self.info_details = QLabel("")
        self.info_details.setStyleSheet("color: #8b949e; line-height: 1.4;")
        
        right_layout.addWidget(self.info_name)
        right_layout.addWidget(self.info_path)
        right_layout.addWidget(self.info_details)

        # --- 중요 인사이트 및 프로젝트 설정 박스 ---
        from PySide6.QtWidgets import QGroupBox
        self.insights_box = QGroupBox("중요 인사이트 및 프로젝트 설정")
        self.insights_box.setStyleSheet("""
            QGroupBox {
                border: 1px solid #30363d;
                border-radius: 6px;
                margin-top: 6px;
                padding-top: 14px;
                font-weight: bold;
                color: #58a6ff;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                subcontrol-position: top left;
                left: 8px;
                padding: 0 3px;
                background-color: #161b22;
            }
        """)
        insights_layout = QVBoxLayout(self.insights_box)
        insights_layout.setContentsMargins(10, 10, 10, 10)
        insights_layout.setSpacing(6)

        # 위험도 표시
        risk_title_layout = QHBoxLayout()
        risk_lbl = QLabel("수정 위험도 지수:")
        risk_lbl.setStyleSheet("color: #8b949e; font-size: 11px;")
        self.risk_val_lbl = QLabel("0%")
        self.risk_val_lbl.setStyleSheet("font-weight: bold; color: #56d364; font-size: 11px;")
        risk_title_layout.addWidget(risk_lbl)
        risk_title_layout.addWidget(self.risk_val_lbl)
        risk_title_layout.addStretch()
        insights_layout.addLayout(risk_title_layout)

        self.risk_bar = QProgressBar()
        self.risk_bar.setFixedHeight(8)
        self.risk_bar.setRange(0, 100)
        self.risk_bar.setValue(0)
        self.risk_bar.setTextVisible(False)
        self.risk_bar.setStyleSheet("""
            QProgressBar {
                background-color: #21262d;
                border: 1px solid #30363d;
                border-radius: 4px;
            }
            QProgressBar::chunk {
                background-color: #56d364;
                border-radius: 3px;
            }
        """)
        insights_layout.addWidget(self.risk_bar)

        self.insights_lbl = QLabel("분석된 인사이트가 없습니다.")
        self.insights_lbl.setWordWrap(True)
        self.insights_lbl.setStyleSheet("color: #c9d1d9; line-height: 1.4; font-size: 11px;")
        insights_layout.addWidget(self.insights_lbl)

        # 스타일 라이브러리 복구 버튼
        self.repair_btn = QPushButton("스타일 라이브러리 설정 수정")
        self.repair_btn.setStyleSheet("""
            QPushButton {
                background-color: #238636;
                border: 1px solid #2ea043;
                color: #ffffff;
                font-weight: bold;
                border-radius: 5px;
                padding: 4px 8px;
                font-size: 11px;
            }
            QPushButton:hover {
                background-color: #2ea043;
            }
            QPushButton:disabled {
                background-color: #21262d;
                border-color: #30363d;
                color: #8b949e;
            }
        """)
        self.repair_btn.clicked.connect(self.repair_style_library)
        self.repair_btn.setVisible(False)
        insights_layout.addWidget(self.repair_btn)

        right_layout.addWidget(self.insights_box)

        # 관계 리스트 뷰
        right_layout.addWidget(QLabel("<b>상위 참조 (이 파일을 참조하는 부모들)</b>"))

        self.parent_list = QListWidget()
        self.parent_list.doubleClicked.connect(self.on_parent_double_clicked)
        right_layout.addWidget(self.parent_list, 1)

        right_layout.addWidget(QLabel("<b>하위 참조 (이 파일이 바라보는 자식들)</b>"))
        self.child_list = QListWidget()
        self.child_list.doubleClicked.connect(self.on_child_double_clicked)
        right_layout.addWidget(self.child_list, 1)

        # 스플리터 비율 및 결합
        splitter.addWidget(left_pane)
        splitter.addWidget(center_widget)
        splitter.addWidget(right_pane)
        splitter.setSizes([260, 600, 340])

        # --- 하단 상태표시줄 ---
        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        
        self.progress_bar = QProgressBar()
        self.progress_bar.setMaximumWidth(180)
        self.progress_bar.setVisible(False)
        self.status_bar.addPermanentWidget(self.progress_bar)
        
        self.status_bar.showMessage("준비 완료")

    # --- 파일/폴더 핸들링 ---

    def browse_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Vault 작업 폴더 선택")
        if folder:
            self.dir_input.setText(folder)

    def log_status(self, msg):
        self.status_bar.showMessage(msg)

    # --- 백그라운드 스캔 비동기 처리 ---

    def start_project_scan(self):
        root = self.dir_input.text().strip()
        if not root or not os.path.exists(root):
            self.status_bar.showMessage("유효한 디렉토리 경로를 선택하세요.")
            return

        self.scan_btn.setEnabled(False)
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(True)

        self.worker = ScanWorker(self.scanner, root)
        self.worker.progress.connect(self.on_scan_progress)
        self.worker.finished.connect(self.on_scan_finished)
        self.worker.start()

    @Slot(int, str)
    def on_scan_progress(self, val, msg):
        if val < 0:
            self.status_bar.showMessage(msg)
            self.progress_bar.setVisible(False)
            self.scan_btn.setEnabled(True)
        else:
            self.progress_bar.setValue(val)
            self.status_bar.showMessage(msg)

    @Slot(list, list, list)
    def on_scan_finished(self, files, folders, relations):
        self.progress_bar.setVisible(False)
        self.scan_btn.setEnabled(True)
        self.status_bar.showMessage(f"분석 완료: 파일 {len(files)}개, 연결 관계 {len(relations)}개 추출")

        # 관계 그래프 구성
        self.graph.clear()
        self.graph.set_root_dir(self.dir_input.text().strip())
        for f in files:
            self.graph.add_node(f)
        for d in folders:
            self.graph.add_node(d)
        for r in relations:
            self.graph.add_edge(r)

        # 순환 참조 탐색 및 IPJ 파일 색인 캐싱
        self.cycle_nodes = self.graph.find_cycles()
        self.ipj_files = [f.full_path for f in files if f.extension == ".ipj"]
        
        # 내보내기 버튼 활성화
        self.export_btn.setEnabled(True)

        # 좌측 리스트 데이터 갱신

        self.update_file_list()

    def update_file_list(self):
        self.file_list.clear()
        
        # 확장자를 가진 파일 노드들만 필터링하여 정렬
        sorted_keys = sorted(
            [k for k, v in self.graph.nodes.items() if v.extension],
            key=lambda k: self.graph.nodes[k].file_name
        )
        
        for k in sorted_keys:
            node = self.graph.nodes[k]
            item = QListWidgetItem(node.file_name)
            item.setToolTip(node.full_path)
            item.setData(Qt.UserRole, k)
            self.file_list.addItem(item)
            
        self.file_count_lbl.setText(f"총 {self.file_list.count()}개 CAD 파일")

    def filter_file_list(self):
        query = self.search_input.text().strip().lower()
        visible_count = 0
        for i in range(self.file_list.count()):
            item = self.file_list.item(i)
            match = query in item.text().lower() or query in item.toolTip().lower()
            item.setHidden(not match)
            if match:
                visible_count += 1
        self.file_count_lbl.setText(f"검색 결과: {visible_count} / {self.file_list.count()}개 파일")

    # --- UI 연동 및 상세 뷰어 ---

    def on_file_selected(self):
        selected_items = self.file_list.selectedItems()
        if not selected_items:
            return
            
        node_key = selected_items[0].data(Qt.UserRole)
        self.focus_node(node_key)

    def update_risk_bar(self, value):
        """위험도 수치에 따라 프로그레스바 강도 및 색상을 동적으로 업데이트 (G->Y->R)"""
        self.risk_val_lbl.setText(f"{value}%")
        self.risk_bar.setValue(value)
        if value < 30:
            color = "#56d364" # 연두 (안전)
        elif value < 70:
            color = "#e3b341" # 노랑/주황 (주의)
        else:
            color = "#ff7b72" # 주홍/빨강 (위험)
            
        self.risk_val_lbl.setStyleSheet(f"font-weight: bold; color: {color}; font-size: 11px;")
        self.risk_bar.setStyleSheet(f"""
            QProgressBar {{
                background-color: #21262d;
                border: 1px solid #30363d;
                border-radius: 4px;
            }}
            QProgressBar::chunk {{
                background-color: {color};
                border-radius: 3px;
            }}
        """)

    def focus_node(self, node_key):
        self.current_focus_node = node_key
        node = self.graph.nodes.get(node_key)
        if not node:
            return

        # 인스펙터 상세 패널 표시
        self.info_name.setText(node.file_name)
        self.info_path.setText(node.full_path)
        self.info_path.setCursorPosition(0)

        # 파일 메타데이터 가독성 개선 출력
        size_kb = node.file_size / 1024.0
        size_str = f"{size_kb:.2f} KB" if size_kb < 1024 else f"{(size_kb/1024.0):.2f} MB"
        details_txt = (
            f"<b>확장자:</b> {node.extension.upper()}<br>"
            f"<b>파일 크기:</b> {size_str}<br>"
            f"<b>상태:</b> {'정상 (디스크 존재)' if node.exists else '참조 누락 (분실)'}<br>"
            f"<b>위치:</b> {'내부 파일' if not node.is_external else '외부 의존성 파일'}"
        )
        self.info_details.setText(details_txt)

        # --- 위험도 지수 계산 ---
        risk_score = 0
        if not node.exists:
            risk_score += 40
        if node_key in self.cycle_nodes:
            risk_score += 30
            
        missing_children = sum(1 for c_key, _ in self.graph.get_out_edges(node_key) if not self.graph.nodes.get(c_key) or not self.graph.nodes[c_key].exists)
        if missing_children > 0:
            risk_score += 20
            
        in_deg = self.graph.get_in_degree(node_key)
        risk_score += min(50, in_deg * 15)
        
        if len(node_key) > 200:
            risk_score += 10
            
        risk_score = min(100, risk_score)
        self.update_risk_bar(risk_score)

        # --- 상세 인사이트 생성 ---
        insights = []
        
        # 영향도 분석
        if in_deg > 0:
            insights.append(f"• 수정/삭제 시 상위 <b>{in_deg}개</b> 파일에 직접적인 연쇄 영향이 발생합니다.")
        else:
            insights.append("• 상위 참조가 없는 최상위 파일이거나 사용처가 없는 독립(고아) 파일입니다.")
            
        # 순환 참조
        if node_key in self.cycle_nodes:
            insights.append("<span style='color: #ff7b72;'>• <b>순환 참조 감지:</b> 이 파일은 의존성 순환 고리에 있습니다.</span>")
            
        # 자식 유실
        if missing_children > 0:
            insights.append(f"<span style='color: #ff7b72;'>• <b>참조 유실:</b> 하위 자식 파일 중 {missing_children}개가 존재하지 않습니다.</span>")
            
        # 경로 길이
        if len(node_key) > 260:
            insights.append(f"<span style='color: #e3b341;'>• <b>경로 초과:</b> 파일 경로가 260자를 초과합니다. ({len(node_key)}자)</span>")

        # 인벤터 프로젝트 및 스타일 라이브러리 검증
        from scanner import get_style_library_status
        ipj_status = ""
        style_library_val = None
        
        if self.ipj_files:
            ipj_path = self.ipj_files[0]
            status_desc, can_repair, style_library_val = get_style_library_status(ipj_path)
            ipj_name = os.path.basename(ipj_path)
            insights.append(f"• <b>프로젝트 설정:</b> {ipj_name}")
            insights.append(f"• <b>스타일 라이브러리:</b> {status_desc}")
            
            # 스타일 설정이 No인 경우의 경고
            if style_library_val and style_library_val.lower() == 'no':
                insights.append("<span style='color: #ff7b72;'>• 스타일 라이브러리가 비활성화(No)되어 있습니다.</span>")
                if node.extension in {'.idw', '.dwg'}:
                    insights.append("<span style='color: #ff7b72;'>• <b>도면 스타일 경고:</b> 도면의 폰트, 치수선 스타일이 유실될 수 있습니다.</span>")
                    
            self.repair_btn.setVisible(can_repair)
        else:
            insights.append("• <b>프로젝트 설정:</b> 분석 폴더 내 .ipj 파일 없음")
            self.repair_btn.setVisible(False)

        self.insights_lbl.setText("<br>".join(insights))

        # 부모/자식 리스트 갱신
        self.update_parent_child_lists(node_key)

        # 그래픽 관계 캔버스 새로고침
        self.render_relation_graph(node_key)

    def repair_style_library(self):
        """스타일 라이브러리 설정을 대화상자를 통해 수정하고 .ipj 파일에 저장"""
        if not self.ipj_files:
            return
            
        ipj_path = self.ipj_files[0]
        from scanner import get_style_library_status, update_style_library_setting
        from PySide6.QtWidgets import QMessageBox
        
        # 현재 값 획득
        _, _, current_val = get_style_library_status(ipj_path)
        if current_val is None:
            current_val = "Read Only"
            
        dialog = StyleLibraryEditDialog(current_val, self)
        if dialog.exec() == QDialog.Accepted:
            new_val = dialog.get_selected_value()
            success, msg = update_style_library_setting(ipj_path, new_val)
            if success:
                QMessageBox.information(self, "설정 완료", f"프로젝트 파일의 스타일 라이브러리 설정을 '{new_val}'(으)로 성공적으로 변경했습니다.")
                if self.current_focus_node:
                    self.focus_node(self.current_focus_node)
            else:
                QMessageBox.critical(self, "오류 발생", f"설정 변경 실패: {msg}")

    def export_csv_report(self):
        """프로젝트 분석 결과를 csv 파일로 한글 안 깨지게 내보내기"""
        if not self.graph.nodes:
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.warning(self, "경고", "내보낼 분석 결과가 존재하지 않습니다. 먼저 프로젝트 분석을 완료하십시오.")
            return
            
        import csv
        from PySide6.QtWidgets import QFileDialog, QMessageBox
        
        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "분석 보고서 저장",
            os.path.join(os.path.expanduser("~"), "Downloads", "link_doctor_report.csv"),
            "CSV Files (*.csv)"
        )
        
        if not file_path:
            return
            
        try:
            with open(file_path, 'w', encoding='utf-8-sig', newline='') as f:
                writer = csv.writer(f)
                writer.writerow([
                    "파일명", "확장자", "크기(Bytes)", "디스크 존재여부", "상위 참조수(In-Degree)", 
                    "하위 참조수(Out-Degree)", "순환참조 여부", "유실된 자식 수", "외부 참조 여부", "절대경로"
                ])
                
                for path, node in self.graph.nodes.items():
                    if not node.extension:
                        continue
                        
                    in_deg = self.graph.get_in_degree(path)
                    out_deg = self.graph.get_out_degree(path)
                    in_cycle = "Yes" if path in self.cycle_nodes else "No"
                    
                    missing_children = sum(
                        1 for c_key, _ in self.graph.get_out_edges(path)
                        if not self.graph.nodes.get(c_key) or not self.graph.nodes[c_key].exists
                    )
                    
                    writer.writerow([
                        node.file_name,
                        node.extension.upper(),
                        node.file_size,
                        "Yes" if node.exists else "No",
                        in_deg,
                        out_deg,
                        in_cycle,
                        missing_children,
                        "Yes" if node.is_external else "No",
                        node.full_path
                    ])
                    
            QMessageBox.information(self, "내보내기 완료", f"성공적으로 분석 보고서를 저장했습니다:\n{file_path}")
        except Exception as e:
            QMessageBox.critical(self, "오류 발생", f"보고서 저장 중 오류가 발생했습니다: {e}")


    def update_parent_child_lists(self, node_key):
        self.parent_list.clear()
        self.child_list.clear()

        # 부모 목록
        parents = self.graph.get_in_edges(node_key)
        for p_key, rel_type in parents:
            p_node = self.graph.nodes.get(p_key)
            name = p_node.file_name if p_node else os.path.basename(p_key)
            item = QListWidgetItem(f"{name} [{rel_type}]")
            item.setData(Qt.UserRole, p_key)
            self.parent_list.addItem(item)

        # 자식 목록
        children = self.graph.get_out_edges(node_key)
        for c_key, rel_type in children:
            c_node = self.graph.nodes.get(c_key)
            name = c_node.file_name if c_node else os.path.basename(c_key)
            item = QListWidgetItem(f"{name} [{rel_type}]")
            item.setData(Qt.UserRole, c_key)
            
            # 누락된 파일 표시 구별
            if c_node and not c_node.exists:
                item.setForeground(QColor("#da3633"))
            self.child_list.addItem(item)

    def on_parent_double_clicked(self, index):
        item = self.parent_list.item(index.row())
        if item:
            p_key = item.data(Qt.UserRole)
            self.focus_node(p_key)

    def on_child_double_clicked(self, index):
        item = self.child_list.item(index.row())
        if item:
            c_key = item.data(Qt.UserRole)
            self.focus_node(c_key)

    # --- 그래픽 캔버스 렌더링 및 레이아웃 ---

    def on_depth_changed(self):
        if self.current_focus_node:
            self.render_relation_graph(self.current_focus_node)

    def get_selected_depth(self):
        # 콤보박스에 대입된 텍스트 기준 파싱
        return self.depth_combo.currentIndex() + 1

    def render_relation_graph(self, focus_key):
        self.scene.clear()
        
        # 1. 서브그래프 정보 추출
        depth = self.get_selected_depth()
        node_keys, edges = self.graph.extract_subgraph(focus_key, depth=depth, limit=60)

        # 2. 레이아웃 포지셔닝 계산 (가로 800, 세로 500 영역)
        rect_view = self.graphics_view.viewport().rect()
        w = max(rect_view.width() - 40, 700)
        h = max(rect_view.height() - 40, 480)
        positions = calculate_layout(list(node_keys), edges, w, h, focus_key)

        # 3. 엣지 선 그리기
        for edge in edges:
            sn = normalize_path(edge.source_path)
            dn = normalize_path(edge.target_path)
            if sn not in positions or dn not in positions:
                continue
            
            from_pos = positions[sn]
            to_pos = positions[dn]
            
            edge_item = EdgeItem(from_pos[0], from_pos[1], to_pos[0], to_pos[1], edge.type, edge.source_path, edge.target_path)
            self.scene.addItem(edge_item)

        # 4. 노드 사각형 그리기
        for nkey in node_keys:
            node = self.graph.nodes.get(nkey)
            if not node:
                continue
                
            x, y = positions.get(nkey, (w/2, h/2))
            in_deg = self.graph.get_in_degree(nkey)
            out_deg = self.graph.get_out_degree(nkey)
            
            # 더블 클릭 시 다시 포커싱 되도록 콜백 주입
            node_item = NodeItem(
                node_id=nkey,
                label=node.file_name,
                ext=node.extension,
                in_deg=in_deg,
                out_deg=out_deg,
                exists=node.exists,
                is_external=node.is_external,
                x=x, y=y,
                double_click_callback=self.focus_node,
                graph=self.graph,
                in_cycle=(nkey in self.cycle_nodes)
            )
            self.scene.addItem(node_item)

        # 포커스 뷰 조절
        self.scene.setSceneRect(0, 0, w, h)
        # 화면의 불필요한 스크롤 및 치우침 방지 위해 살짝 뷰 영역 리핏
        self.graphics_view.setSceneRect(self.scene.itemsBoundingRect().adjusted(-50, -50, 50, 50))


    def reset_graph_view(self):
        """줌 배율 및 위치를 1:1로 원상 복구"""
        self.graphics_view.resetTransform()
        if self.current_focus_node:
            self.render_relation_graph(self.current_focus_node)
