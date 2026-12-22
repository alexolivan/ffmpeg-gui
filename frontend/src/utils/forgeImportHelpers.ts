export const VALID_RECIPE_TYPES = [
  'software_build_recipe',
  'ffmpeg_build_recipe',
  'build_recipe',
  'engine_build_recipe',
] as const;

export function getForgeEngineLabel(engine: string): string {
  switch ((engine || '').toLowerCase()) {
    case 'ffmpeg':
      return 'FFmpeg';
    case 'decklink_tools':
      return 'BMD Helper (decklink_tools)';
    case 'pipewire':
      return 'PipeWire';
    case 'icecast2':
      return 'Icecast2';
    case 'mediamtx':
      return 'MediaMTX';
    case 'kiosk_cog':
      return 'Kiosk Cog';
    default:
      return (engine || 'unknown').replace(/_/g, ' ').toUpperCase();
  }
}

export interface RecipeImportInspection {
  valid: boolean;
  reason?: 'invalid_type' | 'missing_recipe';
  targetEngine: string;
  targetEngineLabel: string;
  activeEngineLabel: string;
  recipeName: string;
  engineMismatch: boolean;
  duplicateNameExists: boolean;
  predictedImportedName: string;
}

export function inspectRecipeImport(
  payload: any,
  activeEngineTab: string | undefined,
  existingBuilds: Array<{ name?: string; software_type?: string }>
): RecipeImportInspection {
  const activeEngine = activeEngineTab || '';
  if (!payload || typeof payload !== 'object' || !VALID_RECIPE_TYPES.includes(payload.type)) {
    return {
      valid: false,
      reason: 'invalid_type',
      targetEngine: '',
      targetEngineLabel: '',
      activeEngineLabel: getForgeEngineLabel(activeEngine),
      recipeName: '',
      engineMismatch: false,
      duplicateNameExists: false,
      predictedImportedName: '',
    };
  }

  const recipe = payload.recipe;
  if (!recipe || typeof recipe !== 'object' || Object.keys(recipe).length === 0) {
    return {
      valid: false,
      reason: 'missing_recipe',
      targetEngine: '',
      targetEngineLabel: '',
      activeEngineLabel: getForgeEngineLabel(activeEngine),
      recipeName: '',
      engineMismatch: false,
      duplicateNameExists: false,
      predictedImportedName: '',
    };
  }

  const targetEngine = String(recipe.software_type || payload.software_type || 'ffmpeg');
  const recipeName = String(recipe.name || `Imported-${targetEngine}`);
  const engineMismatch = Boolean(activeEngine && targetEngine !== activeEngine);

  const existingNames = new Set(
    (existingBuilds || [])
      .filter((b) => String(b.software_type || 'ffmpeg') === targetEngine)
      .map((b) => String(b.name || ''))
  );

  const duplicateNameExists = existingNames.has(recipeName);
  let predictedImportedName = recipeName;
  let counter = 1;
  while (existingNames.has(predictedImportedName)) {
    predictedImportedName = `${recipeName}-Imported-${counter}`;
    counter += 1;
  }

  return {
    valid: true,
    targetEngine,
    targetEngineLabel: getForgeEngineLabel(targetEngine),
    activeEngineLabel: getForgeEngineLabel(activeEngine),
    recipeName,
    engineMismatch,
    duplicateNameExists,
    predictedImportedName,
  };
}
