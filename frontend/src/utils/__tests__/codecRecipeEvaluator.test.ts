import { describe, it, expect } from 'vitest';
import {
  evaluateCodecRecipeStatus,
  resolveCompatibleAudioCodecForFileContainer,
  resolveEffectiveFileContainer,
} from '../codecRecipeEvaluator';

describe('codecRecipeEvaluator', () => {
  it('returns info gracefully when codecConfig is absent', () => {
    expect(
      evaluateCodecRecipeStatus({ outputType: 'srt', hasVideo: true, hasAudio: true })
    ).toBe('info');
  });

  it('returns ok when video and audio codecs match destination requirements', () => {
    expect(
      evaluateCodecRecipeStatus({
        outputType: 'srt',
        vcodec: 'h264_vaapi',
        acodec: 'aac',
        hasVideo: true,
        hasAudio: true,
      })
    ).toBe('ok');

    expect(
      evaluateCodecRecipeStatus({
        outputType: 'rtmp',
        vcodec: 'libx264',
        acodec: 'aac',
        hasVideo: true,
        hasAudio: true,
      })
    ).toBe('ok');

    expect(
      evaluateCodecRecipeStatus({
        outputType: 'icecast',
        acodec: 'libmp3lame',
        hasVideo: false,
        hasAudio: true,
      })
    ).toBe('ok');

    expect(
      evaluateCodecRecipeStatus({
        outputType: 'ndi',
        vcodec: 'wrapped_avframe',
        acodec: 'pcm_s16le',
        hasVideo: true,
        hasAudio: true,
      })
    ).toBe('ok');

    expect(
      evaluateCodecRecipeStatus({
        outputType: 'decklink',
        vcodec: 'rawvideo',
        acodec: 'pcm_s16le',
        hasVideo: true,
        hasAudio: true,
      })
    ).toBe('ok');
  });

  it('returns warning for incompatible destination codec combinations', () => {
    expect(
      evaluateCodecRecipeStatus({
        outputType: 'rtmp',
        vcodec: 'hevc_nvenc',
        acodec: 'libopus',
        hasVideo: true,
        hasAudio: true,
      })
    ).toBe('warning');

    expect(
      evaluateCodecRecipeStatus({
        outputType: 'whip',
        vcodec: 'libx264',
        acodec: 'aac',
        hasVideo: true,
        hasAudio: true,
      })
    ).toBe('warning');

    expect(
      evaluateCodecRecipeStatus({
        outputType: 'decklink',
        vcodec: 'libx264',
        acodec: 'pcm_s16le',
        hasVideo: true,
        hasAudio: true,
      })
    ).toBe('warning');

    expect(
      evaluateCodecRecipeStatus({
        outputType: 'icecast',
        acodec: 'pcm_s16le',
        hasVideo: false,
        hasAudio: true,
      })
    ).toBe('warning');
  });

  it('returns info for suboptimal or auto-converted combinations', () => {
    expect(
      evaluateCodecRecipeStatus({
        outputType: 'alsa',
        acodec: 'aac',
        hasVideo: false,
        hasAudio: true,
      })
    ).toBe('info');

    expect(
      evaluateCodecRecipeStatus({
        outputType: 'file',
        vcodec: 'rawvideo',
        acodec: 'pcm_s16le',
        hasVideo: true,
        hasAudio: true,
      })
    ).toBe('info');
  });

  it('evaluates file container audio codec compatibility', () => {
    expect(
      evaluateCodecRecipeStatus({
        outputType: 'file',
        acodec: 'pcm_s16le',
        container: 'mp3',
        hasVideo: false,
        hasAudio: true,
      })
    ).toBe('warning');

    expect(
      evaluateCodecRecipeStatus({
        outputType: 'file',
        acodec: 'pcm_s16le',
        container: 'ogg',
        hasVideo: false,
        hasAudio: true,
      })
    ).toBe('warning');

    expect(
      evaluateCodecRecipeStatus({
        outputType: 'file',
        acodec: 'libmp3lame',
        container: 'mp3',
        hasVideo: false,
        hasAudio: true,
      })
    ).toBe('ok');

    expect(
      evaluateCodecRecipeStatus({
        outputType: 'file',
        acodec: 'copy',
        container: 'mp3',
        hasVideo: false,
        hasAudio: true,
      })
    ).toBe('ok');

    expect(
      evaluateCodecRecipeStatus({
        outputType: 'file',
        acodec: 'pcm_s16le',
        container: 'mka',
        hasVideo: false,
        hasAudio: true,
      })
    ).toBe('ok');
  });

  it('resolves compatible audio codecs and effective containers for file recordings', () => {
    expect(resolveEffectiveFileContainer(undefined, false, false)).toBe('mp3');
    expect(resolveEffectiveFileContainer('mp4', false, false)).toBe('mp3');
    expect(resolveEffectiveFileContainer(undefined, true, false)).toBe('mp4_frag');
    expect(resolveEffectiveFileContainer(undefined, false, true)).toBe('mp3');

    expect(resolveCompatibleAudioCodecForFileContainer('mp3', 'pcm_s16le')).toBe('libmp3lame');
    expect(resolveCompatibleAudioCodecForFileContainer('ogg', 'pcm_s16le')).toBe('libopus');
    expect(resolveCompatibleAudioCodecForFileContainer('flac', 'pcm_s16le')).toBe('flac');
    expect(resolveCompatibleAudioCodecForFileContainer('aac', 'pcm_s16le')).toBe('aac');
    expect(resolveCompatibleAudioCodecForFileContainer('wav', 'aac')).toBe('pcm_s16le');
    expect(resolveCompatibleAudioCodecForFileContainer('mp3', 'copy')).toBeNull();
    expect(resolveCompatibleAudioCodecForFileContainer('mka', 'pcm_s16le')).toBeNull();
  });
});
