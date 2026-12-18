type ToolResultEvent = {
    isError?: boolean;
    toolName: string;
    input: unknown;
};

type ExtensionAPI = {
    on(
        event: 'tool_result',
        handler: (event: ToolResultEvent) => Promise<unknown>,
    ): void;
    exec(command: string, args: string[]): Promise<{ code: number }>;
};

type ToolInput = Record<string, unknown>;


function changedPaths(input: unknown): string[] {
    if (typeof input === 'string') {
        return [input];
    }
    if (input === null || typeof input !== 'object') {
        return [];
    }
    const toolInput = input as ToolInput;
    const paths = toolInput.paths;
    if (Array.isArray(paths)) {
        return paths.filter((path): path is string => typeof path === 'string');
    }
    const path = toolInput.path;
    return typeof path === 'string' ? [path] : [];
}

function touchesSpecification(input: unknown): boolean {
    return changedPaths(input).some(path =>
        /(?:^|\/)(?:openspec\/|docs\/reqstool\/)/.test(path),
    );
}

export default function validateSpecificationArtifacts(pi: ExtensionAPI): void {
    pi.on('tool_result', async event => {
        if (event.isError || !['edit', 'write'].includes(event.toolName)) {
            return;
        }
        const input = event.input as unknown;
        if (!touchesSpecification(input)) {
            return;
        }
        const result = await pi.exec('bash', ['scripts/validate-spec-artifacts.sh']);
        if (result.code !== 0) {
            return {
                isError: true,
                additionalContext:
                    'Specification validation failed after this edit. Fix the artifact before continuing.',
            };
        }
    });
}
