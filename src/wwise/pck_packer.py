import struct
from io import BytesIO
from math import ceil
from pathlib import Path

from src.system.logger import get_logger
from src.wwise.bnk_file import BNKFile

logger = get_logger(__name__)


class PCKPacker:

    MAGIC = b'AKPK'

    def __init__(self, original_pck_path, output_pck_path):

        self.original_pck_path = Path(original_pck_path)
        self.output_pck_path = Path(output_pck_path)

        self.soundbank_titles = {}
        self.soundbank_files = {}
        self.stream_files = {}

        self.language_def = {
            'SFX': 0,
            'ENGLISH': 1,
            'CHINESE': 2,
            'JAPANESE': 3,
            'KOREAN': 4
        }

        self.language_names = {}

        self.file_list = []

    @staticmethod
    def _read_uint32(f):
        return struct.unpack('<I', f.read(4))[0]

    def load_original_pck(self):

        with open(self.original_pck_path, 'rb') as f:

            magic = f.read(4)
            if magic != self.MAGIC:
                raise ValueError(f"Invalid PCK file: expected {self.MAGIC}, got {magic}")

            header_size = self._read_uint32(f)
            version = self._read_uint32(f)
            sec1_size = self._read_uint32(f)
            sec2_size = self._read_uint32(f)
            sec3_size = self._read_uint32(f)

            sec_sum = sec1_size + sec2_size + sec3_size + 0x10
            if sec_sum < header_size:
                sec4_size = self._read_uint32(f)
            else:
                sec4_size = 0

            logger.info(f"Loading original PCK: {self.original_pck_path.name}")
            logger.info(f"  Sections: Banks={sec2_size}, Sounds={sec3_size}, Externals={sec4_size}")

            strings_offset = f.tell()
            if sec1_size > 0:
                lang_count = self._read_uint32(f)
                lang_defs = []
                for i in range(lang_count):
                    lang_offset = self._read_uint32(f)
                    lang_id = self._read_uint32(f)
                    lang_defs.append((lang_id, strings_offset + lang_offset))

                for lang_id, lang_offset in lang_defs:
                    current_pos = f.tell()
                    f.seek(lang_offset)

                    lang_name = ""
                    while True:
                        char_bytes = f.read(2)
                        if char_bytes == b'\x00\x00' or len(char_bytes) < 2:
                            break
                        try:
                            lang_name += char_bytes.decode('utf-16-le')
                        except Exception:
                            break

                    if lang_name:
                        lang_name_upper = lang_name.upper()

                        lang_name_base = lang_name_upper.split('(')[0]

                        if lang_name_base in self.language_def:
                            lang_id_for_name = self.language_def[lang_name_base]
                        elif lang_name_upper not in self.language_def:
                            self.language_def[lang_name_upper] = len(self.language_def)
                            lang_id_for_name = self.language_def[lang_name_upper]
                        else:
                            lang_id_for_name = self.language_def[lang_name_upper]

                        self.language_names[lang_id] = lang_name

                    f.seek(current_pos)

            f.seek(strings_offset + sec1_size)

            self._load_section(f, sec2_size, self.soundbank_titles, use_8byte_id=False)
            self._load_section(f, sec3_size, self.soundbank_files, use_8byte_id=False)
            self._load_section(f, sec4_size, self.stream_files, use_8byte_id=True)

        file_index = len(self.file_list)
        self.file_list.append(open(self.original_pck_path, 'rb'))

        logger.info(f"  Loaded: {self._get_all_files(self.soundbank_titles)} banks, "
              f"{self._get_all_files(self.soundbank_files)} bank files, "
              f"{self._get_all_files(self.stream_files)} stream files")

    def _get_all_files(self, section_map):

        total = 0
        for lang_id in section_map:
            if isinstance(section_map[lang_id], dict):
                total += len(section_map[lang_id])
        return total

    def _load_section(self, f, section_size, target_map, use_8byte_id=False):

        if section_size == 0:
            return

        file_count = struct.unpack('<I', f.read(4))[0]
        if file_count == 0:
            return

        file_index = 0

        for i in range(file_count):
            if use_8byte_id:
                file_id = struct.unpack('<Q', f.read(8))[0]
            else:
                file_id = struct.unpack('<I', f.read(4))[0]

            blocksize = struct.unpack('<I', f.read(4))[0]
            size = struct.unpack('<I', f.read(4))[0]
            offset_block = struct.unpack('<I', f.read(4))[0]
            lang_id = struct.unpack('<I', f.read(4))[0]

            if blocksize != 0:
                offset = offset_block * blocksize
            else:
                offset = offset_block

            if lang_id not in target_map:
                target_map[lang_id] = {}

            target_map[lang_id][file_id] = [(file_index, size, offset)]

    def replace_file(self, file_id, replacement_file_path, lang_id=0, target_section='soundbank_files'):

        replacement_file_path = Path(replacement_file_path)

        if not replacement_file_path.exists():
            raise FileNotFoundError(f"Replacement file not found: {replacement_file_path}")

        file_index = len(self.file_list)
        file_obj = open(replacement_file_path, 'rb')
        self.file_list.append(file_obj)

        file_obj.seek(0, 2)
        file_size = file_obj.tell()
        file_obj.seek(0)

        found_section = None
        for section_name, section_map in [
            ('soundbank_titles', self.soundbank_titles),
            ('soundbank_files', self.soundbank_files),
            ('stream_files', self.stream_files)
        ]:
            if lang_id in section_map and file_id in section_map[lang_id]:
                found_section = section_map
                break

        if found_section is None:
            section_map_dict = {
                'soundbank_titles': self.soundbank_titles,
                'soundbank_files': self.soundbank_files,
                'stream_files': self.stream_files
            }
            if file_id > 0xFFFFFFFF:
                found_section = self.stream_files
            else:
                found_section = section_map_dict[target_section]
            if lang_id not in found_section:
                found_section[lang_id] = {}

        if lang_id not in found_section:
            found_section[lang_id] = {}
        found_section[lang_id][file_id] = [(file_index, file_size, 0)]

        logger.info(f"  Replaced ID {file_id} with {replacement_file_path.name} ({file_size} bytes)")

    def merge_bnk_wems(self, bnk_id, mod_wem_map, patch_bnk_wems=None, lang_id=0):
        # mod_wem_map {wem_id: path_or_bytes}; patch_bnk_wems {wem_id: bytes} = pristine override WEMs from Patch.pck.
        # Transport override WEMs missing from the BNK so the override-null trick doesn't drop audio, then apply mods.
        # Precedence: mod > streaming pristine > Patch.pck pristine (missing only).
        lang_name = self.language_names.get(lang_id, f'lang_{lang_id}')
        logger.info(f"\n  Merging BNK {bnk_id} (lang_id={lang_id}, {lang_name})...")

        if lang_id not in self.soundbank_titles or bnk_id not in self.soundbank_titles[lang_id]:
            logger.error(f"    Error: BNK {bnk_id} not found in original PCK with lang_id={lang_id} ({lang_name})")
            return

        file_index, size, offset = self.soundbank_titles[lang_id][bnk_id][0]
        original_file = self.file_list[file_index]
        original_file.seek(offset)
        bnk_bytes = original_file.read(size)

        try:
            bnk = BNKFile(bnk_bytes=bnk_bytes)
        except Exception as e:
            logger.error(f"    Error loading BNK: {e}")
            return

        streaming_wems = set(bnk.list_wems())

        transported = 0
        if patch_bnk_wems:
            for wem_id, wem_bytes in patch_bnk_wems.items():
                if wem_id in streaming_wems:
                    continue
                bnk.add_wem(wem_id, wem_bytes)
                transported += 1
            if transported:
                logger.info(f"    Transported {transported} pristine WEM(s) from Patch.pck override")

        replaced = 0
        for wem_id, mod_data in (mod_wem_map or {}).items():
            if isinstance(mod_data, (bytes, bytearray)):
                mod_bytes = bytes(mod_data)
            else:
                with open(mod_data, 'rb') as mod_file:
                    mod_bytes = mod_file.read()
            if wem_id in bnk.list_wems():
                try:
                    bnk.replace_wem(wem_id, wem_bytes=mod_bytes)
                except KeyError:
                    bnk.add_wem(wem_id, mod_bytes)
            else:
                bnk.add_wem(wem_id, mod_bytes)
            replaced += 1

        modified_bnk_bytes = bnk.get_bytes()
        new_file_index = len(self.file_list)
        temp_bnk = BytesIO(modified_bnk_bytes)
        temp_bnk.seek(0)
        self.file_list.append(temp_bnk)

        self.soundbank_titles[lang_id][bnk_id] = [(new_file_index, len(modified_bnk_bytes), 0)]

        logger.info(f"[OK] Merged BNK {bnk_id}: {replaced} mod WEM(s), {transported} transported, new size: {len(modified_bnk_bytes)} bytes")

    def _append_bnk_raw(self, bnk_id, bnk_bytes, lang_id):
        # Append the bytes as a new file and point soundbank_titles at them.
        # The rebuild pack path picks up the new size and offset from there.
        new_file_index = len(self.file_list)
        self.file_list.append(BytesIO(bnk_bytes))
        self.soundbank_titles.setdefault(lang_id, {})[bnk_id] = [(new_file_index, len(bnk_bytes), 0)]

    def replace_bnk_raw(self, bnk_id, new_bnk_bytes, lang_id=0):
        # Swap a BNK's bytes wholesale (used after HIRC patching changed its size).
        if lang_id not in self.soundbank_titles or bnk_id not in self.soundbank_titles[lang_id]:
            logger.warning(f"  replace_bnk_raw: BNK {bnk_id} not found (lang_id={lang_id})")
            return False
        self._append_bnk_raw(bnk_id, new_bnk_bytes, lang_id)
        logger.info(f"  replace_bnk_raw: BNK {bnk_id} -> {len(new_bnk_bytes)} bytes")
        return True

    def add_bnk_raw(self, bnk_id, bnk_bytes, lang_id=0):
        # Add a brand-new BNK to this pck (an orphan Patch.pck BNK with no SoundBank home).
        if lang_id in self.soundbank_titles and bnk_id in self.soundbank_titles[lang_id]:
            logger.warning(f"  add_bnk_raw: BNK {bnk_id} already present (lang_id={lang_id})")
            return False
        self._append_bnk_raw(bnk_id, bnk_bytes, lang_id)
        logger.info(f"  add_bnk_raw: added BNK {bnk_id} -> {len(bnk_bytes)} bytes (lang_id={lang_id})")
        return True

    def add_or_replace_bnk_raw(self, bnk_id, bnk_bytes, fallback_lang=0):
        # Replace the BNK in whichever language it already lives, else add it under fallback_lang.
        existing_lang = next((lang for lang, bnks in self.soundbank_titles.items() if bnk_id in bnks), None)
        if existing_lang is not None:
            return self.replace_bnk_raw(bnk_id, bnk_bytes, existing_lang)
        return self.add_bnk_raw(bnk_id, bnk_bytes, fallback_lang)

    def pack(self):

        logger.info(f"\nBuilding PCK file: {self.output_pck_path}")

        with open(self.output_pck_path, 'wb') as f:

            f.write(self.MAGIC)

            bt_size, bt_langid, bt_hash, bt_file_size = self._precalculate_section(self.soundbank_titles, base_count=5)
            bf_size, bf_langid, bf_hash, bf_file_size = self._precalculate_section(self.soundbank_files, base_count=5)
            sf_size, sf_langid, sf_hash, sf_file_size = self._precalculate_section(self.stream_files, base_count=6)

            langid = list(set(bt_langid + bf_langid + sf_langid + [0]))
            language_map = self._build_language_map(langid)
            language_map_size = len(language_map)

            header_size = language_map_size + bt_size + bf_size + sf_size + 20

            f.write(struct.pack('<6I', header_size, 1, language_map_size, bt_size, bf_size, sf_size))

            f.write(language_map)
            header_size += 8

            bt_write_info = self._build_file_table(f, bt_hash, header_size, use_8byte_id=False)
            header_size += bt_file_size

            bf_write_info = self._build_file_table(f, bf_hash, header_size, use_8byte_id=False)
            header_size += bf_file_size

            sf_write_info = self._build_file_table(f, sf_hash, header_size, use_8byte_id=True)

            self._write_audio_data(f, bt_write_info)
            self._write_audio_data(f, bf_write_info)
            self._write_audio_data(f, sf_write_info)

        logger.info(f"[OK] PCK file created: {self.output_pck_path}")
        logger.info(f"  Size: {self.output_pck_path.stat().st_size:,} bytes")

    def _precalculate_section(self, section_map, base_count):

        size = 1
        hash_data = {}
        files_size = 0
        lang_id = list(section_map.keys())

        for single_lang in lang_id:
            lang_map = section_map[single_lang]
            lens = len(lang_map)
            if lens:
                size += lens * base_count

            for file_id in lang_map:
                info = lang_map[file_id][-1]
                files_size += info[1]

                if file_id not in hash_data:
                    hash_data[file_id] = {}
                hash_data[file_id][single_lang] = info

        sorted_hash = sorted(hash_data.items(), key=lambda d: d[0])
        return size * 4, lang_id, sorted_hash, files_size

    def _build_language_map(self, lang_ids):

        lang_str = []
        lang_ids_sorted = sorted(lang_ids, reverse=True)

        for lang_id in lang_ids_sorted:
            if lang_id in self.language_names:

                lang_name = self.language_names[lang_id]
            else:

                langdel = {self.language_def[name]: name.lower() for name in self.language_def}
                if lang_id in langdel:
                    lang_name = langdel[lang_id]
                else:
                    lang_name = f"lang_{lang_id}"

            encoded = ""
            for char in lang_name:
                encoded += char
            lang_bytes = (encoded.encode('utf-16-le') + b'\x00\x00')
            lang_str.append(lang_bytes)

        fbuf = BytesIO()
        lens = len(lang_ids_sorted)
        fbuf.write(struct.pack('<I', lens))

        lang_str_offset = 8 * lens + 4
        for i, lang_id in enumerate(lang_ids_sorted):
            fbuf.write(struct.pack('<I', lang_str_offset))
            fbuf.write(struct.pack('<I', lang_id))
            lang_str_offset += len(lang_str[i])

        for lang_bytes in lang_str:
            fbuf.write(lang_bytes)

        return fbuf.getvalue()

    def _build_file_table(self, f, map_data, init_offset, use_8byte_id=False):

        file_list = []

        # One row is emitted per (file_id, lang) pair, so the count is the total rows.
        # A unique-id count would undercount when an id repeats across languages.
        total_rows = sum(len(lang_dict) for _, lang_dict in map_data)
        f.write(struct.pack('<I', total_rows))

        for hash_info in map_data:
            file_id, lang_dict = hash_info
            lang_items = sorted(lang_dict.items(), key=lambda d: d[0])

            for lang_id, file_info in lang_items:
                package_id, file_size, origin_offset = file_info

                # Past 4 GiB the start is stored in blocks, so the data moves up to the next block boundary.
                offset_multiplicand = (init_offset >> 32) + 1
                offset_multiplier = ceil(init_offset / offset_multiplicand)
                fill_bytes = offset_multiplier * offset_multiplicand - init_offset

                file_list.append((package_id, file_size, origin_offset, fill_bytes))

                if use_8byte_id:
                    f.write(struct.pack('<Q', file_id))
                else:
                    f.write(struct.pack('<I', file_id))

                f.write(struct.pack('<4I', offset_multiplicand, file_size, offset_multiplier, lang_id))

                init_offset += (fill_bytes + file_size)

        return file_list

    def _write_audio_data(self, f, file_list):

        for package_id, file_size, origin_offset, fill_bytes in file_list:
            if fill_bytes:
                f.write(b'\xFF' * fill_bytes)

            file_obj = self.file_list[package_id]
            file_obj.seek(origin_offset)
            data = file_obj.read(file_size)
            f.write(data)

    def close(self):

        for f in self.file_list:
            f.close()
        self.file_list = []

    def __del__(self):

        self.close()
