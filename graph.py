import os
import math
from collections import deque
from scanner import normalize_path, FileNode, FileRelation

class RelationGraph:
    def __init__(self):
        self.nodes = {}  # normalized_path -> FileNode
        self.edges = []  # List of FileRelation
        self.edge_set = set()  # Set of "source|target|type"
        self.out_edges = {}  # normalized_path -> List of (target, type)
        self.in_edges = {}  # normalized_path -> List of (source, type)
        self.root_dir = ""

    def set_root_dir(self, root_dir):
        self.root_dir = normalize_path(root_dir)

    def clear(self):
        self.nodes.clear()
        self.edges.clear()
        self.edge_set.clear()
        self.out_edges.clear()
        self.in_edges.clear()
        self.root_dir = ""

    def add_node(self, node):
        key = node.normalized_path
        if not key:
            return
            
        if key not in self.nodes:
            self.nodes[key] = node
            # 루트 폴더 밖에 위치한 외부 파일 판별
            if self.root_dir and not key.startswith(self.root_dir):
                node.is_external = True

    def add_edge(self, relation):
        src_norm = normalize_path(relation.source_path)
        dst_norm = normalize_path(relation.target_path)
        if not src_norm or not dst_norm:
            return
            
        edge_key = f"{src_norm}|{dst_norm}|{relation.type}"
        if edge_key in self.edge_set:
            return
        self.edge_set.add(edge_key)
        self.edges.append(relation)

        if src_norm not in self.out_edges:
            self.out_edges[src_norm] = []
        self.out_edges[src_norm].append((dst_norm, relation.type))

        if dst_norm not in self.in_edges:
            self.in_edges[dst_norm] = []
        self.in_edges[dst_norm].append((src_norm, relation.type))

        # 대상 노드가 노드 목록에 없는 경우 미해석 노드로 새로 추가
        if dst_norm not in self.nodes:
            self.nodes[dst_norm] = FileNode(relation.target_path, exists=relation.is_resolved, is_dir=False)
            if self.root_dir and not dst_norm.startswith(self.root_dir):
                self.nodes[dst_norm].is_external = True

    def get_out_edges(self, normalized_path):
        return self.out_edges.get(normalized_path, [])

    def get_in_edges(self, normalized_path):
        return self.in_edges.get(normalized_path, [])

    def get_in_degree(self, normalized_path):
        return len(self.in_edges.get(normalized_path, []))

    def get_out_degree(self, normalized_path):
        return len(self.out_edges.get(normalized_path, []))

    def find_cycles(self):
        """그래프 전체에서 순환 참조를 검출하여 순환 고리에 속한 노드 집합을 반환"""
        visited = set()
        rec_stack = set()
        cycle_nodes = set()
        
        def dfs(node):
            visited.add(node)
            rec_stack.add(node)
            
            for target, _ in self.get_out_edges(node):
                if target not in visited:
                    if dfs(target):
                        cycle_nodes.add(node)
                elif target in rec_stack:
                    cycle_nodes.add(node)
                    cycle_nodes.add(target)
            
            rec_stack.remove(node)
            return node in cycle_nodes

        for node in self.nodes:
            if node not in visited:
                dfs(node)
                
        return cycle_nodes


    def extract_subgraph(self, center_node=None, depth=2, limit=80):
        """특정 노드를 중심으로 깊이(depth)만큼의 주변 관계망을 추출"""
        if not self.nodes:
            return set(), []

        selected = set()

        if center_node and center_node in self.nodes:
            selected.add(center_node)
            queue = deque([(center_node, 0)])

            while queue:
                current, dist = queue.popleft()
                if dist >= depth:
                    continue

                # 하위 참조 (Outgoing) 수집
                for target, _ in self.get_out_edges(current):
                    if target not in selected:
                        selected.add(target)
                        queue.append((target, dist + 1))
                        
                # 상위 참조 (Incoming) 수집
                for source, _ in self.get_in_edges(current):
                    if source not in selected:
                        selected.add(source)
                        queue.append((source, dist + 1))
        else:
            # 기본적으로 진입 차수가 0인 루트급 노드들부터 시작하여 그래프 채우기
            roots = [n for n in self.nodes.keys() if self.nodes[n].extension and self.get_in_degree(n) == 0][:8]
            if not roots:
                roots = list(self.nodes.keys())[:8]

            selected.update(roots)
            queue = deque([(r, 0) for r in roots])

            while queue and len(selected) < limit:
                current, dist = queue.popleft()
                if dist >= depth:
                    continue

                for target, _ in self.get_out_edges(current):
                    if len(selected) >= limit:
                        break
                    if target not in selected:
                        selected.add(target)
                        queue.append((target, dist + 1))

        # 노드 개수 초과 시, 연결 차수(In+Out Degree)가 높은 중요도 순으로 자름
        if len(selected) > limit:
            selected = sorted(selected, key=lambda n: self.get_in_degree(n) + self.get_out_degree(n), reverse=True)[:limit]
            selected = set(selected)

        # 서브그래프 노드들 간에 연결된 엣지만 수집
        sub_edges = []
        for e in self.edges:
            sn = normalize_path(e.source_path)
            dn = normalize_path(e.target_path)
            if sn in selected and dn in selected:
                sub_edges.append(e)

        return selected, sub_edges

def calculate_layout(node_keys, edges, width, height, focus_node=None):
    """계층형(Layered) 레이아웃 알고리즘: 관계망의 흐름(부모 -> 포커스 -> 자식)을 한눈에 파악할 수 있도록 정돈된 그리드로 배치"""
    if not node_keys:
        return {}
    if len(node_keys) == 1:
        return {node_keys[0]: (width / 2, height / 2)}

    # 각 노드의 깊이(Layer)를 저장할 사전
    layers = {}
    from collections import deque

    # 포커스 노드가 있는 경우, BFS를 수행하여 상대적 깊이(계층) 설정
    if focus_node and focus_node in node_keys:
        layers[focus_node] = 0
        
        # 인접 리스트 빌드
        out_adj = {k: [] for k in node_keys}
        in_adj = {k: [] for k in node_keys}
        for e in edges:
            s = normalize_path(e.source_path)
            d = normalize_path(e.target_path)
            if s in out_adj and d in out_adj:
                out_adj[s].append(d)
                in_adj[d].append(s)
                
        # 하위 참조 방향 (오른쪽으로 정렬: +1, +2, ...)
        queue = deque([focus_node])
        while queue:
            curr = queue.popleft()
            curr_layer = layers[curr]
            for target in out_adj[curr]:
                if target not in layers:
                    layers[target] = curr_layer + 1
                    queue.append(target)
                    
        # 상위 참조 방향 (왼쪽으로 정렬: -1, -2, ...)
        queue = deque([focus_node])
        while queue:
            curr = queue.popleft()
            curr_layer = layers[curr]
            for source in in_adj[curr]:
                if source not in layers:
                    layers[source] = curr_layer - 1
                    queue.append(source)
    else:
        # 포커스 노드가 없는 경우: 확장자 유형별 논리 계층 구분
        # 도면(.idw) -> 좌측, 어셈블리(.iam) -> 중앙, 파트(.ipt) -> 우측
        for key in node_keys:
            ext = os.path.splitext(key)[1].lower()
            if ext == ".idw":
                layers[key] = -1
            elif ext == ".iam":
                layers[key] = 0
            else:
                layers[key] = 1

    # 레이어 값이 할당되지 않은 노드는 안전 장치로 기본 1번 레이어 지정
    for key in node_keys:
        if key not in layers:
            layers[key] = 1

    # 레이어 번호별로 노드들 그룹화
    layer_groups = {}
    for key in node_keys:
        lvl = layers[key]
        if lvl not in layer_groups:
            layer_groups[lvl] = []
        layer_groups[lvl].append(key)

    # 레이어 키 정렬
    sorted_layers = sorted(layer_groups.keys())
    num_layers = len(sorted_layers)

    pos = {}
    cx = width / 2
    cy = height / 2

    # 열 너비 설정
    if num_layers > 1:
        col_width = (width - 160) / (num_layers - 1)
        col_width = max(200, min(col_width, 320))
    else:
        col_width = 240

    total_w = col_width * (num_layers - 1)
    start_x = cx - total_w / 2

    for idx, lvl in enumerate(sorted_layers):
        x = start_x + idx * col_width
        
        # 일관되고 정돈된 정렬을 위해 파일 이름 순서로 노드 배치
        nodes_in_layer = sorted(layer_groups[lvl], key=lambda k: os.path.basename(k).lower())
        count = len(nodes_in_layer)
        
        # 행 높이 설정 (노드가 한 화면에 겹치지 않게 여유 공간 지정)
        row_height = 68
        total_h = row_height * (count - 1)
        start_y = cy - total_h / 2
        
        # 상하 캔버스 경계 보정 및 압축 배치 처리
        if start_y < 60:
            start_y = 60
            if count > 1:
                row_height = max(52, (height - 120) / (count - 1))

        for r_idx, key in enumerate(nodes_in_layer):
            y = start_y + r_idx * row_height
            pos[key] = (x, y)

    return pos

