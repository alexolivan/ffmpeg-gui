import { describe, it, expect } from 'vitest';
import { getForgeEngineLabel, inspectRecipeImport } from '../forgeImportHelpers';

describe('forgeImportHelpers', () => {
  it('rejects invalid recipe types or missing recipe payloads', () => {
    expect(inspectRecipeImport({ type: 'other' }, 'ffmpeg', []).valid).toBe(false);
    expect(inspectRecipeImport({ type: 'software_build_recipe', recipe: {} }, 'ffmpeg', []).valid).toBe(false);
  });

  it('detects cross-engine import and duplicate name matching backend -Imported-N suffix', () => {
    const existingBuilds = [
      { name: 'Helper estable con soporte NDI', software_type: 'decklink_tools' },
      { name: 'Helper estable con soporte NDI-Imported-1', software_type: 'decklink_tools' },
    ];
    const payload = {
      type: 'software_build_recipe',
      software_type: 'decklink_tools',
      recipe: {
        name: 'Helper estable con soporte NDI',
        software_type: 'decklink_tools',
      },
    };

    const res = inspectRecipeImport(payload, 'ffmpeg', existingBuilds);
    expect(res.valid).toBe(true);
    expect(res.engineMismatch).toBe(true);
    expect(res.targetEngine).toBe('decklink_tools');
    expect(res.targetEngineLabel).toBe(getForgeEngineLabel('decklink_tools'));
    expect(res.activeEngineLabel).toBe('FFmpeg');
    expect(res.duplicateNameExists).toBe(true);
    expect(res.predictedImportedName).toBe('Helper estable con soporte NDI-Imported-2');
  });

  it('allows clean same-engine non-duplicate import with no warnings', () => {
    const existingBuilds = [
      { name: 'Estable', software_type: 'ffmpeg' },
    ];
    const payload = {
      type: 'software_build_recipe',
      software_type: 'ffmpeg',
      recipe: {
        name: 'Estable con soporte NDI',
        software_type: 'ffmpeg',
      },
    };

    const res = inspectRecipeImport(payload, 'ffmpeg', existingBuilds);
    expect(res.valid).toBe(true);
    expect(res.engineMismatch).toBe(false);
    expect(res.duplicateNameExists).toBe(false);
    expect(res.predictedImportedName).toBe('Estable con soporte NDI');
  });
});
