import os
import sys
import glob
import subprocess
import json
import re
import argparse
import shutil
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed, ProcessPoolExecutor

def natural_sort_key(s):
    """
    Sorts strings containing numbers naturally (e.g., '1.mp3', '2.mp3', '10.mp3').
    """
    return [int(text) if text.isdigit() else text.lower()
            for text in re.split('([0-9]+)', str(s))]


def transcode_to_aac(args):
    """Transcode a single file to AAC. Used for parallel processing."""
    input_path, output_path, bitrate = args
    cmd = [
        'ffmpeg', '-y', '-i', str(input_path),
        '-c:a', 'aac', '-b:a', bitrate,
        '-vn',  # No video
        str(output_path)
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        return input_path, False, result.stderr
    return input_path, True, None


class AudiobookBuilder:
    def __init__(self, input_dir, parallel=False, workers=None, bitrate='128k', title=None, author=None):
        self.input_dir = Path(input_dir).resolve()
        if not self.input_dir.exists():
            raise FileNotFoundError(f"Directory not found: {self.input_dir}")
        
        self.book_title = title or self.input_dir.name
        self.book_author = author
        self.cover_image = None
        self.audio_files = []
        self.chapters = []
        self.parallel = parallel
        self.workers = workers or min(8, os.cpu_count() or 4)
        self.bitrate = bitrate
        self.can_stream_copy = False
        self._temp_cover = None  # Track if we extracted a temp cover
    
    def extract_embedded_cover(self, audio_file):
        """Attempts to extract embedded cover art from an audio file."""
        # Create temp file path for extracted cover
        temp_cover = self.input_dir / ".extracted_cover.jpg"
        
        cmd = [
            'ffmpeg', '-y', '-i', str(audio_file),
            '-an',  # No audio
            '-vcodec', 'mjpeg',  # Output as JPEG
            '-frames:v', '1',  # Only first frame
            str(temp_cover)
        ]
        
        result = subprocess.run(cmd, capture_output=True, text=True)
        
        if result.returncode == 0 and temp_cover.exists() and temp_cover.stat().st_size > 0:
            return temp_cover
        
        # Cleanup if failed
        if temp_cover.exists():
            temp_cover.unlink()
        return None
    
    def scan_directory(self):
        """Scans for audio files and Cover image."""
        print(f"Scanning directory: {self.input_dir}")
        
        # Find all MP3 and M4A files
        mp3_files = list(self.input_dir.glob("*.mp3"))
        m4a_files = list(self.input_dir.glob("*.m4a"))
        files = mp3_files + m4a_files
        self.audio_files = sorted(files, key=lambda f: natural_sort_key(f.name))
        
        if not self.audio_files:
            print("No audio files found (mp3/m4a)!")
            sys.exit(1)
            
        print(f"Found {len(self.audio_files)} audio files.")

        # Find Cover Image (jpg, png, jpeg)
        image_extensions = ['*.jpg', '*.jpeg', '*.png']
        for ext in image_extensions:
            images = list(self.input_dir.glob(ext))
            # Skip hidden files (like our extracted cover)
            images = [img for img in images if not img.name.startswith('.')]
            if images:
                self.cover_image = images[0]
                print(f"Found cover image: {self.cover_image.name}")
                break
        
        # Fallback: try to extract embedded cover from first audio file
        if not self.cover_image and self.audio_files:
            print("No standalone cover image found. Checking for embedded cover art...")
            extracted = self.extract_embedded_cover(self.audio_files[0])
            if extracted:
                self.cover_image = extracted
                self._temp_cover = extracted  # Mark for cleanup
                print(f"✓ Extracted embedded cover from: {self.audio_files[0].name}")
            else:
                print("Warning: No cover image found. Audiobook will have no cover.")

    def get_file_info(self, file_path):
        """Returns duration and codec of audio file using ffprobe."""
        cmd = [
            'ffprobe', 
            '-v', 'quiet', 
            '-print_format', 'json', 
            '-show_format',
            '-show_streams',
            str(file_path)
        ]
        result = subprocess.run(cmd, capture_output=True, text=True)
        try:
            data = json.loads(result.stdout)
            duration = float(data['format']['duration'])
            # Get audio codec from first audio stream
            codec = None
            for stream in data.get('streams', []):
                if stream.get('codec_type') == 'audio':
                    codec = stream.get('codec_name')
                    break
            return file_path, duration, codec
        except (KeyError, json.JSONDecodeError, ValueError) as e:
            print(f"Error reading info for {file_path}: {e}")
            sys.exit(1)

    def analyze_audio_files(self):
        """Analyzes all audio files in parallel to get durations and codecs."""
        print(f"Analyzing {len(self.audio_files)} audio files (parallel)...")
        
        file_info = {}  # file_path -> (duration, codec)
        codecs_found = set()
        
        # Use ThreadPoolExecutor for parallel ffprobe calls
        max_workers = min(self.workers, len(self.audio_files))
        
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = {executor.submit(self.get_file_info, f): f for f in self.audio_files}
            
            for future in as_completed(futures):
                file_path, duration, codec = future.result()
                file_info[file_path] = (duration, codec)
                if codec:
                    codecs_found.add(codec)
        
        # Determine if we can use stream copy (all files are AAC)
        self.can_stream_copy = codecs_found == {'aac'}
        
        if self.can_stream_copy:
            print("✓ All files are AAC - will use stream copy (no transcoding)")
        else:
            print(f"✓ Found codecs: {', '.join(codecs_found)} - will transcode to AAC")
        
        return file_info

    def parallel_transcode(self, temp_dir):
        """Transcode all non-AAC files to AAC in parallel."""
        print(f"Transcoding {len(self.audio_files)} files to AAC using {self.workers} workers...")
        
        # Prepare transcoding tasks
        tasks = []
        transcoded_files = []
        
        for i, file_path in enumerate(self.audio_files):
            output_path = temp_dir / f"{i:04d}_{file_path.stem}.m4a"
            tasks.append((file_path, output_path, self.bitrate))
            transcoded_files.append(output_path)
        
        # Execute parallel transcoding
        completed = 0
        failed = []
        
        with ProcessPoolExecutor(max_workers=self.workers) as executor:
            futures = {executor.submit(transcode_to_aac, task): task for task in tasks}
            
            for future in as_completed(futures):
                input_path, success, error = future.result()
                completed += 1
                if success:
                    print(f"  [{completed}/{len(tasks)}] ✓ {input_path.name}")
                else:
                    print(f"  [{completed}/{len(tasks)}] ✗ {input_path.name}: {error}")
                    failed.append(input_path)
        
        if failed:
            print(f"Error: Failed to transcode {len(failed)} files")
            sys.exit(1)
        
        print(f"✓ All files transcoded successfully")
        return transcoded_files

    def generate_metadata_file(self, output_path, file_info):
        """Generates FFMPEG metadata file with chapters."""
        print("Generating chapter metadata...")
        
        content = [';FFMETADATA1', f"title={self.book_title}"]
        if self.book_author:
            content.append(f"artist={self.book_author}")
        
        current_time = 0
        
        for file_path in self.audio_files:
            duration, _ = file_info[file_path]
            end_time = current_time + duration
            
            # Chapter name is filename without extension
            chapter_title = file_path.stem
            
            start_ms = int(current_time * 1000)
            end_ms = int(end_time * 1000)
            
            content.append("[CHAPTER]")
            content.append("TIMEBASE=1/1000")
            content.append(f"START={start_ms}")
            content.append(f"END={end_ms}")
            content.append(f"title={chapter_title}")
            
            current_time = end_time
            
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write("\n".join(content))
            
        return content

    def create_concat_list(self, output_path, files=None):
        """Creates a text file for ffmpeg concat demuxer."""
        if files is None:
            files = self.audio_files
        with open(output_path, 'w', encoding='utf-8') as f:
            for file_path in files:
                # Escape single quotes for ffmpeg concat file
                safe_path = str(file_path).replace("'", "'\\''")
                f.write(f"file '{safe_path}'\n")

    def build(self):
        self.scan_directory()
        
        # Parallel analysis of audio files
        file_info = self.analyze_audio_files()
        
        # Temp files
        concat_list_path = "ffmpeg_inputs.txt"
        metadata_path = "ffmpeg_metadata.txt"
        output_filename = f"{self.book_title}.m4a"
        temp_dir = None
        files_to_concat = self.audio_files
        
        try:
            # If parallel mode and need transcoding, do parallel pre-transcoding
            if self.parallel and not self.can_stream_copy:
                temp_dir = Path(self.input_dir) / ".audiobook_temp"
                temp_dir.mkdir(exist_ok=True)
                
                transcoded_files = self.parallel_transcode(temp_dir)
                files_to_concat = transcoded_files
                # After parallel transcoding, we can use stream copy for merging
                self.can_stream_copy = True
            
            self.create_concat_list(concat_list_path, files_to_concat)
            self.generate_metadata_file(metadata_path, file_info)
            
            if self.can_stream_copy:
                print(f"Merging to {output_filename} (stream copy)...")
            else:
                print(f"Converting to {output_filename} (transcoding to AAC)...")
            
            # Construct FFMPEG command
            cmd = ['ffmpeg', '-y', '-f', 'concat', '-safe', '0', '-i', concat_list_path]
            
            # Input metadata
            cmd.extend(['-i', metadata_path])
            
            # Input cover if exists
            if self.cover_image:
                cmd.extend(['-i', str(self.cover_image)])
            
            # Map streams
            cmd.extend(['-map_metadata', '1'])
            cmd.extend(['-map', '0:a'])
            
            if self.cover_image:
                cmd.extend(['-map', '2:v'])
                cmd.extend(['-c:v', 'mjpeg'])
                cmd.extend(['-disposition:v', 'attached_pic'])
            
            # Audio encoding: stream copy if AAC, otherwise transcode
            if self.can_stream_copy:
                cmd.extend(['-c:a', 'copy'])
            else:
                cmd.extend(['-c:a', 'aac', '-b:a', self.bitrate])
            
            cmd.append(output_filename)
            
            print("Running FFMPEG...")
            subprocess.run(cmd, check=True)
            
            print(f"\n✓ Success! Audiobook created: {output_filename}")
            
        except subprocess.CalledProcessError as e:
            print(f"Error running ffmpeg: {e}")
        finally:
            # Cleanup temp files
            if os.path.exists(concat_list_path):
                os.remove(concat_list_path)
            if os.path.exists(metadata_path):
                os.remove(metadata_path)
            # Cleanup temp directory
            if temp_dir and temp_dir.exists():
                shutil.rmtree(temp_dir)
                print("Cleaned up temporary files.")
            # Cleanup extracted cover if we created one
            if self._temp_cover and self._temp_cover.exists():
                self._temp_cover.unlink()


def main():
    parser = argparse.ArgumentParser(
        description='Build an M4A audiobook from audio files with chapter markers.',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  %(prog)s                                     # Interactive mode
  %(prog)s /path/to/audiobook/folder
  %(prog)s /path/to/folder --parallel          # Use parallel transcoding (faster for MP3)
  %(prog)s /path/to/folder --parallel -j 4     # Use 4 parallel workers
  %(prog)s /path/to/folder --bitrate 64k       # Lower bitrate for smaller file
        """
    )
    
    parser.add_argument('directory', nargs='?', default=None, help='Directory containing audio files')
    parser.add_argument(
        '-p', '--parallel',
        action='store_true',
        help='Enable parallel transcoding (faster for MP3 files, uses more CPU and temp disk space)'
    )
    parser.add_argument(
        '-j', '--jobs',
        type=int,
        default=None,
        help=f'Number of parallel workers (default: min(8, cpu_count))'
    )
    parser.add_argument(
        '-b', '--bitrate',
        default='128k',
        help='Audio bitrate for transcoding (default: 128k)'
    )
    parser.add_argument(
        '-t', '--title',
        default=None,
        help='Book title (default: directory name)'
    )
    parser.add_argument(
        '-a', '--author',
        default=None,
        help='Book author'
    )
    
    args = parser.parse_args()
    
    # Interactive mode if no directory provided
    directory = args.directory
    title = args.title
    author = args.author
    parallel = args.parallel
    
    if not directory:
        print("=== Audiobook Builder (Interactive Mode) ===")
        print()
        directory = input("Enter the path to audio files directory: ").strip()
        if not directory:
            print("Error: Directory path is required.")
            sys.exit(1)
        # Expand ~ and resolve path
        directory = os.path.expanduser(directory)
        
        # Prompt for title if not provided
        if not title:
            default_title = Path(directory).name
            title_input = input(f"Enter book title [{default_title}]: ").strip()
            title = title_input if title_input else default_title
        
        # Prompt for author if not provided
        if not author:
            author_input = input("Enter author name (optional): ").strip()
            author = author_input if author_input else None
        
        # Prompt for parallel mode if not specified via command line
        if not parallel:
            parallel_input = input("Enable parallel transcoding? (faster for MP3) [y/N]: ").strip().lower()
            parallel = parallel_input in ('y', 'yes')
        
        print()
    
    builder = AudiobookBuilder(
        directory,
        parallel=parallel,
        workers=args.jobs,
        bitrate=args.bitrate,
        title=title,
        author=author
    )
    builder.build()


if __name__ == "__main__":
    main()
