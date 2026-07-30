import os
import re
import logging
from concurrent.futures import ThreadPoolExecutor

SUPPORTED_EXTS = {".iam", ".ipt", ".idw", ".ipn", ".dwg", ".ipj"}
REFERENCE_EXTS = {".iam", ".ipt", ".idw", ".ipn", ".dwg"}

ABS_REF_REGEX = re.compile(r'(?i)[a-z]:[\\/][^:*?"<>|\r\n\t]{1,280}\.(?:iam|ipt|idw|ipn|dwg)')
REL_REF_REGEX = re.compile(r'(?i)[\w][\w\s\-().]{2,158}\w\.(?:iam|ipt|idw|ipn|dwg)')

def normalize_path(path):
    try:
        return os.path.abspath(path).lower().rstrip('\\/')
    except Exception:
        return path.replace('/', '\\').lower().rstrip('\\/')

class FileNode:
    def __init__(self, full_path, exists=True, is_dir=False):
        self.full_path = full_path
        self.normalized_path = normalize_path(full_path)
        self.file_name = os.path.basename(full_path)
        self.extension = os.path.splitext(self.file_name)[1].lower() if not is_dir else ""
        self.directory = os.path.dirname(full_path) if not is_dir else full_path
        self.file_size = 0
        self.last_modified = None
        self.exists = exists
        self.is_external = False
        
        if exists and not is_dir:
            try:
                stat = os.stat(full_path)
                self.file_size = stat.st_size
                self.last_modified = stat.st_mtime
            except Exception:
                pass

class FileRelation:
    def __init__(self, source_path, target_path, rel_type="Reference", is_resolved=True):
        self.source_path = source_path
        self.target_path = target_path
        self.type = rel_type  # 'Reference', 'Assembly', 'Drawing', 'Presentation', 'External'
        self.is_resolved = is_resolved

class VaultFileScanner:
    def __init__(self, log_callback=None):
        self.log_callback = log_callback or (lambda msg: None)

    def log(self, message):
        self.log_callback(message)

    def discover_files(self, root_dir, progress_callback=None):
        """1단계: 파일 시스템 탐색"""
        self.log(f"=== 1단계: 파일 탐색 시작: {root_dir} ===")
        files = []
        folders = []
        
        try:
            for root, dirs, filenames in os.walk(root_dir):
                for d in dirs:
                    folder_path = os.path.join(root, d)
                    folders.append(FileNode(folder_path, exists=True, is_dir=True))
                    
                for f in filenames:
                    ext = os.path.splitext(f)[1].lower()
                    if ext in SUPPORTED_EXTS:
                        file_path = os.path.join(root, f)
                        files.append(FileNode(file_path, exists=True, is_dir=False))
                        
                if progress_callback and len(files) % 100 == 0:
                    progress_callback(len(files), f"파일 탐색 중... {len(files)}개 발견")
        except Exception as e:
            self.log(f"파일 탐색 중 오류 발생: {e}")
            
        self.log(f"파일 탐색 완료: {len(files)}개 파일, {len(folders)}개 폴더 발견")
        return files, folders

    def extract_references(self, files, root_dir, progress_callback=None):
        """2단계: 파일 참조 관계 추출"""
        self.log("=== 2단계: 참조 관계 분석 시작 ===")
        relations = []
        supported_files = [f for f in files if f.extension in REFERENCE_EXTS]
        
        # 이름-경로 인덱스 구축 (참조 해석용)
        name_index = {}
        for f in files:
            name_lower = f.file_name.lower()
            if name_lower not in name_index:
                name_index[name_lower] = []
            name_index[name_lower].append(f.full_path)
            
        total = len(supported_files)
        processed = 0
        
        # 멀티스레딩 활용한 고속 참조 추출
        def process_file(file_node):
            nonlocal processed
            rels = self._heuristic_extract_references(file_node.full_path, name_index)
            processed += 1
            if progress_callback and processed % 50 == 0:
                progress_callback(processed, f"참조 분석 중... ({processed}/{total})")
            return rels

        with ThreadPoolExecutor(max_workers=4) as executor:
            results = executor.map(process_file, supported_files)
            for r_list in results:
                relations.extend(r_list)
                
        self.log(f"참조 관계 분석 완료: 총 {len(relations)}개 관계 발견")
        return relations

    def _heuristic_extract_references(self, src_path, name_index):
        results = []
        seen = set()
        src_dir = os.path.dirname(src_path)
        src_norm = normalize_path(src_path)
        
        try:
            if not os.path.exists(src_path):
                return results
                
            file_size = os.path.getsize(src_path)
            # 최대 2MB까지 읽어 바이너리 파싱 수행
            read_length = min(file_size, 2 * 1024 * 1024)
            with open(src_path, 'rb') as f:
                data = f.read(read_length)
                
            candidates = set()
            
            # Latin1 디코딩 매칭 (바이너리 문자 무시하고 텍스트 검색 가능)
            try:
                text_latin1 = data.decode('latin-1')
                for m in ABS_REF_REGEX.finditer(text_latin1):
                    candidates.add(m.group(0))
                for m in REL_REF_REGEX.finditer(text_latin1):
                    candidates.add(m.group(0))
            except Exception:
                pass
                
            # UTF-16LE 디코딩 매칭 (널 바이트 비율이 높을 때 대비)
            null_count = data.count(0)
            if null_count > max(8, len(data) // 8):
                try:
                    text_utf16 = data.decode('utf-16-le', errors='ignore')
                    for m in ABS_REF_REGEX.finditer(text_utf16):
                        candidates.add(m.group(0))
                    for m in REL_REF_REGEX.finditer(text_utf16):
                        candidates.add(m.group(0))
                except Exception:
                    pass
                    
            # 추출된 후보군 경로 매칭 해결
            for cand in sorted(candidates):
                resolved = self._resolve_candidate(cand, src_dir, name_index)
                if not resolved:
                    continue
                    
                norm = normalize_path(resolved)
                if norm == src_norm or norm in seen:
                    continue
                    
                seen.add(norm)
                ext = os.path.splitext(resolved)[1].lower()
                rel_type = "Reference"
                if ext == ".iam":
                    rel_type = "Assembly"
                elif ext == ".idw":
                    rel_type = "Drawing"
                elif ext == ".ipn":
                    rel_type = "Presentation"
                    
                results.append(FileRelation(
                    source_path=src_path,
                    target_path=resolved,
                    rel_type=rel_type,
                    is_resolved=os.path.exists(resolved)
                ))
        except Exception as e:
            self.log(f"참조 추출 실패: {os.path.basename(src_path)} - {e}")
            
        return results

    def _resolve_candidate(self, candidate, src_dir, name_index):
        c = candidate.strip().strip('\'"').replace('/', '\\').replace('\0', '')
        if not c or len(c) > 320:
            return None
            
        ext = os.path.splitext(c)[1].lower()
        if ext not in REFERENCE_EXTS:
            return None
            
        try:
            # 1. 절대 경로인 경우
            if os.path.isabs(c) or (len(c) > 1 and c[1] == ':'):
                p = os.path.abspath(c)
                if os.path.exists(p):
                    return p
                base_name = os.path.basename(p).lower()
                if base_name in name_index and len(name_index[base_name]) == 1:
                    return name_index[base_name][0]
                return None
                
            # 2. 상대 경로인 경우
            local = os.path.abspath(os.path.join(src_dir, c))
            if os.path.exists(local):
                return local
                
            # 3. 로컬 파일명 매칭 탐색
            rel_base = os.path.basename(c).lower()
            if rel_base in name_index:
                options = name_index[rel_base]
                if len(options) == 1:
                    return options[0]
                
                # 동일 디렉터리 내에 있는 파일 우선
                src_dir_norm = normalize_path(src_dir)
                same_dir = [o for o in options if normalize_path(os.path.dirname(o)) == src_dir_norm]
                if len(same_dir) == 1:
                    return same_dir[0]
        except Exception:
            pass
            
        return None


def get_style_library_status(ipj_path):
    """Autodesk Inventor 프로젝트 파일(.ipj)에서 스타일 라이브러리 사용 정보를 XML 파싱하여 반환"""
    if not os.path.exists(ipj_path):
        return "프로젝트 파일 유실됨", False, None
    try:
        with open(ipj_path, 'rb') as f:
            content_bytes = f.read()
        
        content_str = None
        for encoding in ['utf-16', 'utf-8', 'utf-16-le', 'utf-16-be', 'latin-1']:
            try:
                content_str = content_bytes.decode(encoding)
                break
            except Exception:
                continue
        
        if content_str is None:
            return "파일 인코딩 분석 실패", False, None
            
        import re
        match = re.search(r'<UseStylesFolder>(.*?)</UseStylesFolder>', content_str)
        if match:
            val = match.group(1).strip()
            val_lower = val.lower()
            if val_lower == 'yes':
                return "연결됨 (읽기/쓰기 가능)", True, val
            elif val_lower == 'read only' or val_lower == 'readonly':
                return "연결됨 (읽기 전용)", True, val
            elif val_lower == 'no':
                return "연결 안 됨 (스타일 사용 안 함)", True, val
            else:
                return f"알 수 없음 ({val})", True, val
        else:
            return "설정 태그 없음 (UseStylesFolder)", True, None
    except Exception as e:
        return f"분석 오류: {str(e)}", False, None


def update_style_library_setting(ipj_path, new_value):
    """Autodesk Inventor 프로젝트 파일(.ipj)의 스타일 라이브러리 설정을 안전하게 수정하여 저장"""
    if not os.path.exists(ipj_path):
        return False, "파일이 존재하지 않습니다."
    try:
        with open(ipj_path, 'rb') as f:
            content_bytes = f.read()
        
        detected_encoding = None
        content_str = None
        for encoding in ['utf-16', 'utf-8', 'utf-16-le', 'utf-16-be', 'latin-1']:
            try:
                content_str = content_bytes.decode(encoding)
                detected_encoding = encoding
                break
            except Exception:
                continue
                
        if content_str is None or detected_encoding is None:
            return False, "파일 인코딩을 판별할 수 없습니다."
            
        import re
        if re.search(r'<UseStylesFolder>(.*?)</UseStylesFolder>', content_str):
            new_content = re.sub(
                r'<UseStylesFolder>(.*?)</UseStylesFolder>',
                f'<UseStylesFolder>{new_value}</UseStylesFolder>',
                content_str
            )
        else:
            if '<DesignDataFolder>' in content_str:
                new_content = content_str.replace(
                    '<DesignDataFolder>',
                    f'<DesignDataFolder>\n      <UseStylesFolder>{new_value}</UseStylesFolder>'
                )
            else:
                return False, "DesignDataFolder 설정을 찾을 수 없습니다."
        
        with open(ipj_path, 'wb') as f:
            f.write(new_content.encode(detected_encoding))
        return True, "성공"
    except Exception as e:
        return False, f"쓰기 오류: {str(e)}"

