import React from 'react';
import { UrjaSetuLogo } from '../common/UrjaSetuLogo';

interface HeaderProps {
  onReturnToLanding?: () => void;
}

export const Header: React.FC<HeaderProps> = ({ onReturnToLanding }) => {
  return (
    <header className="relative flex items-center justify-center h-16 px-6 border-b border-[#14243A] bg-[#060E1A]/95 backdrop-blur-md z-20 shrink-0">
      <UrjaSetuLogo
        size="md"
        showDescriptor={true}
        onClick={onReturnToLanding}
        className="cursor-pointer"
      />
    </header>
  );
};
